"""Governance layer tests for defense packs, risks, readiness, and guardrails."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import audit_defense, constitution_guard, insights, ops_index, readiness_check, risk_review
from tests.workflows.legal_assertions import canonical_legal_assertions


class TestGovernance(unittest.TestCase):
    def _write_json(self, path: Path, payload: dict) -> None:
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    def test_defense_pack_reconstructs_timeline(self) -> None:
        notice_id = "notice-defense"
        job_id = "job-defense"
        counter_id = "counter-defense"
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            data_dir = root / "data"
            notices_dir = data_dir / "notices"
            transmissions_dir = data_dir / "transmissions"
            counters_dir = data_dir / "counter_notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            counters_dir.mkdir(parents=True, exist_ok=True)

            notice = {
                "notice_id": notice_id,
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
                "legal_assertions": canonical_legal_assertions(),
                "state": "approved",
            }
            self._write_json(notices_dir / f"{notice_id}.json", notice)

            transmission = {
                "job_id": job_id,
                "notice_id": notice_id,
                "provider_id": "provider-1",
                "method": "email",
                "adapter_id": "adapter-1",
                "state": "ready_for_manual",
                "created_by": "actor-1",
                "created_at": "2026-01-20T12:00:00Z",
                "send_plan": {"payload": {"to": "abuse@example.com", "body": "Body"}},
                "receipt": None,
                "retry_history": [],
                "rate_limit_key": "provider-1:email",
                "last_error": None,
            }
            self._write_json(transmissions_dir / f"{job_id}.json", transmission)

            counter_notice = {
                "counter_notice_id": counter_id,
                "original_notice_id": notice_id,
                "matter_id": "matter-1",
                "provider_id": "provider-1",
                "received_at": "2026-01-21T12:00:00Z",
                "state": "awaiting_attorney_decision",
                "restoration_window": {"earliest_at": "2026-01-25T12:00:00Z"},
            }
            self._write_json(counters_dir / f"{counter_id}.json", counter_notice)

            audit_path = data_dir / "audit.log"
            events = [
                {
                    "timestamp": "2026-01-19T12:00:00Z",
                    "actor_id": "actor-1",
                    "action": "build_canonical_notice",
                    "before": {},
                    "after": {"notice_id": notice_id},
                    "meta": {},
                },
                {
                    "timestamp": "2026-01-20T10:00:00Z",
                    "actor_id": "actor-2",
                    "action": "NOTICE_APPROVED",
                    "before": {},
                    "after": {"notice_id": notice_id},
                    "meta": {},
                },
            ]
            with audit_path.open("w", encoding="utf-8") as handle:
                for event in events:
                    handle.write(json.dumps(event, sort_keys=True, ensure_ascii=True))
                    handle.write("\n")

            with (
                patch("engine.audit_defense._data_dir", return_value=data_dir),
                patch("engine.audit_defense._audit_log_path", return_value=audit_path),
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.counter_notice_store._counter_dir", return_value=counters_dir),
            ):
                pack = audit_defense.generate_defense_pack(notice_id, format="json")

            timeline_states = {entry["state"] for entry in pack["timeline"]}
            self.assertIn("draft", timeline_states)
            self.assertIn("approved", timeline_states)
            self.assertEqual(pack["notices"][0]["notice_id"], notice_id)
            self.assertEqual(pack["transmissions"][0]["job_id"], job_id)
            self.assertEqual(pack["counter_notices"][0]["counter_notice_id"], counter_id)

    def test_risk_review_flags_patterns(self) -> None:
        now = datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)

            for idx in range(3):
                notice = {
                    "notice_id": f"notice-amb-{idx}",
                    "claim_type": "copyright_infringement",
                    "copyrighted_works": ["Work"],
                    "infringing_locations": ["https://example.com/infringe"],
                    "evidence_package": {"state": "locked", "lock_hash": "hash"},
                    "provider_routing": {
                        "provider_id": "provider-amb",
                        "resolution_status": "provider_ambiguous",
                        "override": {"reason": "Reviewed"},
                    },
                    "statements": {
                        "good_faith_belief": True,
                        "accuracy_and_authority_under_penalty_of_perjury": True,
                    },
                    "legal_assertions": canonical_legal_assertions(),
                    "state": "approved",
                    "updated_at": (now - timedelta(days=10)).isoformat(),
                }
                self._write_json(notices_dir / f"notice-amb-{idx}.json", notice)

            audit_path = base_dir / "audit.log"
            rejection = {
                "timestamp": (now - timedelta(days=2)).isoformat(),
                "actor_id": "actor-1",
                "action": "NOTICE_REJECTED",
                "before": {},
                "after": {"notice_id": "notice-rej"},
                "meta": {"reason_code": "insufficient_evidence"},
            }
            job_created = {
                "timestamp": (now - timedelta(days=10)).isoformat(),
                "actor_id": "actor-1",
                "action": "TRANSMISSION_JOB_CREATED",
                "before": {},
                "after": {"job_id": "job-lag"},
                "meta": {},
            }
            job_completed = {
                "timestamp": (now - timedelta(days=1)).isoformat(),
                "actor_id": "actor-1",
                "action": "TRANSMISSION_COMPLETED",
                "before": {},
                "after": {"job_id": "job-lag"},
                "meta": {},
            }
            blocks = [
                {
                    "timestamp": (now - timedelta(hours=1)).isoformat(),
                    "actor_id": "actor-1",
                    "action": "RATE_LIMIT_BLOCKED",
                    "before": {},
                    "after": {},
                    "meta": {"provider_id": "provider-amb"},
                }
                for _ in range(3)
            ]
            with audit_path.open("w", encoding="utf-8") as handle:
                for event in [rejection, rejection, rejection, job_created, job_completed, *blocks]:
                    handle.write(json.dumps(event, sort_keys=True, ensure_ascii=True))
                    handle.write("\n")

            index = ops_index.load_ops_index(base_dir=str(base_dir))
            with patch("engine.risk_review._now_utc", return_value=now):
                report = risk_review.analyze_risks(index)

            risk_types = {risk["risk_type"] for risk in report["risks"]}
            self.assertIn("high_override_frequency", risk_types)
            self.assertIn("repeated_rejection_reason", risk_types)
            self.assertIn("receipt_lag_outlier", risk_types)
            self.assertIn("frequent_rate_limit_blocks", risk_types)

    def test_readiness_check_pass_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            data_dir = root / "data"
            registry_dir = root / "registry" / "providers"
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "notices").mkdir(parents=True, exist_ok=True)
            (data_dir / "transmissions").mkdir(parents=True, exist_ok=True)
            (data_dir / "counter_notices").mkdir(parents=True, exist_ok=True)
            (data_dir / "post_send").mkdir(parents=True, exist_ok=True)
            registry_dir.mkdir(parents=True, exist_ok=True)

            index = {"providers": []}
            self._write_json(registry_dir / "index.json", index)

            provider = {"provider_id": "provider-1", "constraints": {}}
            self._write_json(registry_dir / "provider-1.json", provider)

            stale_job = {
                "job_id": "job-failed",
                "state": "failed",
                "created_at": "2020-01-01T00:00:00Z",
            }
            self._write_json(data_dir / "transmissions" / "job-failed.json", stale_job)

            with patch("engine.readiness_check._root_dir", return_value=root):
                result = readiness_check.run_readiness_check()
            self.assertEqual(result["status"], "WARN")

            provider["constraints"]["rate_limit"] = {"max_per_day": 1}
            self._write_json(registry_dir / "provider-1.json", provider)
            (data_dir / "transmissions" / "job-failed.json").unlink()

            with patch("engine.readiness_check._root_dir", return_value=root):
                result = readiness_check.run_readiness_check()
            self.assertEqual(result["status"], "PASS")

    def test_constitution_guard_detects_forbidden_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            test_file = root / "bad.py"
            test_file.write_text("import requests\n", encoding="utf-8")
            with patch("engine.constitution_guard._source_paths", return_value=[root]):
                violations = constitution_guard.run_guard_checks()
            modules = {violation.get("module") for violation in violations}
            self.assertIn("requests", modules)

    def test_insights_do_not_mutate_notices(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            data_dir = root / "data"
            notices_dir = data_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            notice_path = notices_dir / "notice-1.json"
            notice_payload = {"notice_id": "notice-1", "state": "draft"}
            self._write_json(notice_path, notice_payload)
            before = notice_path.read_text(encoding="utf-8")

            insight = {
                "summary": "Add evidence checklist.",
                "evidence_refs": ["audit:1"],
                "approval": {"approved_by": "actor-1", "approved_at": "2026-01-20T00:00:00Z"},
            }
            with patch("engine.insights._root_dir", return_value=root):
                insights.record_insight(insight, "actor-1")
                after = notice_path.read_text(encoding="utf-8")
                listed = insights.list_insights()

            self.assertEqual(before, after)
            self.assertEqual(len(listed), 1)


if __name__ == "__main__":
    unittest.main()
