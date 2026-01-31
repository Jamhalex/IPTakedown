"""Ops dashboard aggregation and reporting tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import kpi, ops_index, work_queues
import engine.__main__ as engine_main


class TestOpsDashboard(unittest.TestCase):
    def _write_json(self, path: Path, payload: dict) -> None:
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    def test_work_queues_and_kpis(self) -> None:
        now = datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            counter_dir = base_dir / "counter_notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            counter_dir.mkdir(parents=True, exist_ok=True)

            in_review_notice = {
                "notice_id": "notice-review",
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash"},
                "provider_routing": {
                    "provider_id": "provider-1",
                    "resolution_status": "provider_confirmed",
                },
                "statements": {
                    "good_faith_belief": True,
                    "accuracy_and_authority_under_penalty_of_perjury": True,
                },
                "state": "in_review",
            }
            approved_notice = {
                "notice_id": "notice-approved",
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash"},
                "provider_routing": {
                    "provider_id": "provider-2",
                    "resolution_status": "provider_confirmed",
                },
                "statements": {
                    "good_faith_belief": True,
                    "accuracy_and_authority_under_penalty_of_perjury": True,
                },
                "state": "approved",
            }
            self._write_json(notices_dir / "notice-review.json", in_review_notice)
            self._write_json(notices_dir / "notice-approved__official.json", approved_notice)

            job = {
                "job_id": "job-awaiting",
                "notice_id": "notice-job",
                "provider_id": "provider-3",
                "method": "email",
                "adapter_id": "adapter-1",
                "state": "ready_for_manual",
                "created_by": "actor-1",
                "created_at": "2026-01-20T10:00:00Z",
                "send_plan": {},
                "receipt": None,
                "retry_history": [],
                "rate_limit_key": "provider-3:email",
                "last_error": None,
            }
            self._write_json(transmissions_dir / "job-awaiting.json", job)

            counter_notice = {
                "counter_notice_id": "counter-1",
                "original_notice_id": "notice-approved",
                "matter_id": "matter-1",
                "provider_id": "provider-2",
                "received_at": "2026-01-19T12:00:00Z",
                "state": "awaiting_attorney_decision",
                "restoration_window": {
                    "earliest_at": (now + timedelta(days=1)).isoformat(),
                    "latest_at": (now + timedelta(days=2)).isoformat(),
                },
            }
            self._write_json(counter_dir / "counter-1.json", counter_notice)

            audit_path = base_dir / "audit.log"
            rate_limit_event = {
                "timestamp": (now - timedelta(hours=1)).isoformat(),
                "actor_id": "actor-rl",
                "action": "RATE_LIMIT_BLOCKED",
                "before": {},
                "after": {},
                "meta": {"provider_id": "provider-2"},
            }
            with audit_path.open("w", encoding="utf-8") as handle:
                handle.write(json.dumps(rate_limit_event, sort_keys=True, ensure_ascii=True))
                handle.write("\n")

            index = ops_index.load_ops_index(base_dir=str(base_dir))
            queues = work_queues.build_work_queues(index, now.isoformat(), soon_days=[1, 3, 7])
            kpis = kpi.compute_kpis(index)

            ready_to_send_ids = {item["primary_id"] for item in queues["READY_TO_SEND"]}
            awaiting_ids = {item["primary_id"] for item in queues["AWAITING_RECEIPT"]}
            deadline_ids = {item["primary_id"] for item in queues["DEADLINE_SOON"]}

            self.assertIn("notice-approved", ready_to_send_ids)
            self.assertIn("job-awaiting", awaiting_ids)
            self.assertIn("counter-1", deadline_ids)
            self.assertTrue(queues["RATE_LIMIT_BLOCKED_RECENT"])
            self.assertIn("notice_cycle_time_seconds", kpis)
            self.assertIn("counts_by_provider_id", kpis)

    def test_export_reports_writes_files(self) -> None:
        now = datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            notice = {
                "notice_id": "notice-approved",
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash"},
                "provider_routing": {
                    "provider_id": "provider-2",
                    "resolution_status": "provider_confirmed",
                },
                "statements": {
                    "good_faith_belief": True,
                    "accuracy_and_authority_under_penalty_of_perjury": True,
                },
                "state": "approved",
            }
            self._write_json(notices_dir / "notice-approved__official.json", notice)

            outdir = Path(tmpdir) / "reports"
            audit_path = base_dir / "audit.log"
            index = ops_index.load_ops_index(base_dir=str(base_dir))

            with (
                patch("engine.ops_index.load_ops_index") as mocked_index,
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("sys.stdout", new_callable=io.StringIO),
            ):
                mocked_index.return_value = index
                exit_code = engine_main.main(
                    [
                        "engine",
                        "export-reports",
                        "--now",
                        now.isoformat(),
                        "--soon-days",
                        "1,3,7",
                        "--format",
                        "csv",
                        "--outdir",
                        str(outdir),
                    ]
                )
            self.assertEqual(exit_code, 0)
            report_dirs = [path for path in outdir.iterdir() if path.is_dir()]
            self.assertEqual(len(report_dirs), 1)
            report_dir = report_dirs[0]
            self.assertTrue((report_dir / "daily_ops_report.txt").exists())
            self.assertTrue((report_dir / "daily_ops_report.json").exists())
            self.assertTrue((report_dir / "kpi_report.json").exists())
            self.assertTrue((report_dir / "queues_READY_TO_SEND.csv").exists())


if __name__ == "__main__":
    unittest.main()
