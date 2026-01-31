"""Counter-notice deadline workflow tests."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import counter_notice, deadline_store, deadline_worker, deadlines, notice_builder, notice_store
from tests.workflows.legal_assertions import canonical_legal_assertions


class TestCounterDeadlines(unittest.TestCase):
    def _base_notice_payload(self, evidence_state: str = "locked") -> dict:
        return {
            "notice_id": "11111111-1111-1111-1111-111111111111",
            "matter_id": "22222222-2222-2222-2222-222222222222",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Example Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {
                "state": evidence_state,
                "lock_hash": "cccccccccccccccccccccccccccccccc",
            },
            "provider_routing": {
                "provider_id": "33333333-3333-3333-3333-333333333333",
                "resolution_status": "provider_confirmed",
                "adapter_id": "adapter_stub_v1",
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "state": "sent",
            "client_id": "client-001",
            "work_id": "work-001",
            "authority_id": "authority-001",
            "legal_assertions": canonical_legal_assertions(),
        }

    def _counter_input(self) -> dict:
        return {
            "counter_notice_id": "44444444-4444-4444-4444-444444444444",
            "received_at": "2026-01-20T12:00:00Z",
            "source_channel": "email",
            "alleged_infringer": {"name": "Example Person"},
            "signature": {
                "signed_by": "Example Person",
                "signed_at": "2026-01-20T12:00:00Z",
                "type": "electronic",
            },
            "statements": {
                "good_faith_belief_mistake": "I believe the removal was mistaken.",
                "consent_to_jurisdiction": "I consent to jurisdiction.",
            },
            "removed_or_disabled_material_location": ["https://example.com/content"],
        }

    def test_deadline_created_on_counter_received(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with (
                patch("engine.notice_store._root_dir", return_value=root),
                patch("engine.deadline_store._root_dir", return_value=root),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch.dict(os.environ, {"COUNTER_WORKFLOW_ENABLED": "true"}),
            ):
                notice = notice_builder.build_canonical_notice(self._base_notice_payload())
                notice_store.save_notice(notice)
                counter = counter_notice.create_counter_notice(notice.notice_id, "actor", self._counter_input())
                self.assertEqual(counter.state, "received")
                records = deadline_store.list_deadlines()
                self.assertEqual(len(records), 1)
                record = records[0]
                self.assertEqual(record["deadline_type"], "REINSTATEMENT_10_14_BD")
                self.assertEqual(record["status"], "open")
                policy = dict(deadlines.DEFAULT_POLICY)
                window = deadlines.compute_restoration_window(
                    self._counter_input()["received_at"],
                    None,
                    policy,
                )
                self.assertEqual(record["due_at"], window["latest_at"])
                lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
                self.assertTrue(any("COUNTER_NOTICE_RECEIVED" in line for line in lines))
                self.assertTrue(any("COUNTER_DEADLINE_CREATED" in line for line in lines))

    def test_deadline_worker_warns_and_misses(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with (
                patch("engine.deadline_store._root_dir", return_value=root),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch.dict(os.environ, {"COUNTER_WORKFLOW_ENABLED": "true"}),
            ):
                created = deadline_store.create_deadline(
                    counter_notice_id="counter-1",
                    deadline_type="REINSTATEMENT_10_14_BD",
                    due_at="2026-01-10T00:00:00Z",
                    actor_id="actor",
                    notice_id="notice-1",
                    provider_id="provider-1",
                )
                deadline_worker.process_deadlines(
                    now_iso="2026-01-08T00:00:00Z",
                    warn_days=3,
                    actor_id="system",
                )
                warned = deadline_store.load_deadline(created["deadline_id"])
                self.assertEqual(warned["status"], "warned")
                deadline_worker.process_deadlines(
                    now_iso="2026-01-11T00:00:00Z",
                    warn_days=3,
                    actor_id="system",
                )
                missed = deadline_store.load_deadline(created["deadline_id"])
                self.assertEqual(missed["status"], "missed")
                lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
                self.assertTrue(any("COUNTER_DEADLINE_WARNED" in line for line in lines))
                self.assertTrue(any("COUNTER_DEADLINE_MISSED" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
