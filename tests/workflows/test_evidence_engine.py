import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import audit_logger, evidence_engine, notice_builder, rights_registry
from tests.workflows.legal_assertions import canonical_legal_assertions


class TestEvidenceEngine(unittest.TestCase):
    def _read_jsonl(self, path: Path) -> list[dict]:
        if not path.exists():
            return []
        records = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                records.append(json.loads(line))
        return records

    def _seed_rights(self, rights_dir: Path) -> None:
        rights_dir.mkdir(parents=True, exist_ok=True)

        rights_registry.register_client(
            {
                "client_id": "client-1",
                "name": "Client One",
                "contact_info": {"email": "client@example.com"},
                "status": "active",
            }
        )

        rights_registry.register_work(
            {
                "work_id": "work-1",
                "client_id": "client-1",
                "title": "Work One",
                "type": "image",
                "identifiers": [{"type": "internal", "value": "W-1"}],
            }
        )

        rights_registry.register_authority(
            {
                "authority_id": "auth-1",
                "client_id": "client-1",
                "scope": {"action_types": ["takedown"], "all_works": True},
                "signed_at": "2026-01-01T00:00:00Z",
                "document_ref": "contract.pdf",
                "expires_at": "2027-01-01T00:00:00Z",
            }
        )

    def _base_notice_payload(self) -> dict:
        return {
            "notice_id": "notice-1",
            "state": "draft",
            "client_id": "client-1",
            "work_id": "work-1",
            "authority_id": "auth-1",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work One"],
            "infringing_locations": ["https://example.com/infringing"],
            "evidence_package": {
                "state": "locked",
                "lock_hash": "lock-1",
                "evidence_ids": [],
                "item_hashes": [],
            },
            "provider_routing": {
                "provider_id": "provider-1",
                "resolution_status": "provider_confirmed",
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "legal_assertions": canonical_legal_assertions(),
        }

    def test_add_and_lock_evidence_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            rights_dir = base_dir / "rights"
            audit_path = base_dir / "audit.log"

            sample_path = base_dir / "sample.txt"
            sample_path.write_text("hello evidence", encoding="utf-8")

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
            ):
                self._seed_rights(rights_dir)

                rec = evidence_engine.add_evidence_record(
                    kind="text",
                    source_type="manual_upload",
                    source_ref=str(sample_path),
                    actor_id="actor-1",
                    base_dir=str(base_dir),
                )

                self.assertTrue(rec.evidence_id)
                self.assertFalse(rec.locked)
                self.assertTrue(rec.sha256)

                locked = evidence_engine.lock_evidence(
                    rec.evidence_id,
                    actor_id="actor-1",
                    base_dir=str(base_dir),
                )
                self.assertTrue(locked.locked)

                loaded = evidence_engine.get_evidence_record(
                    rec.evidence_id, base_dir=str(base_dir)
                )
                self.assertIsNotNone(loaded)
                assert loaded is not None
                self.assertTrue(loaded.locked)

    def test_notice_creation_requires_locked_evidence_when_ids_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            rights_dir = base_dir / "rights"
            audit_path = base_dir / "audit.log"

            sample_path = base_dir / "sample.txt"
            sample_path.write_text("hello evidence", encoding="utf-8")

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
            ):
                self._seed_rights(rights_dir)

                rec = evidence_engine.add_evidence_record(
                    kind="text",
                    source_type="manual_upload",
                    source_ref=str(sample_path),
                    actor_id="actor-1",
                    base_dir=str(base_dir),
                )

                payload = self._base_notice_payload()
                payload["evidence_package"]["evidence_ids"] = [rec.evidence_id]

                with self.assertRaises(ValueError):
                    notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))

    def test_edit_creates_new_version_when_immutable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            rights_dir = base_dir / "rights"
            audit_path = base_dir / "audit.log"

            sample_path = base_dir / "sample.txt"
            sample_path.write_text("hello evidence", encoding="utf-8")
            updated_path = base_dir / "sample_v2.txt"
            updated_path.write_text("new evidence", encoding="utf-8")

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
                patch.dict(os.environ, {"EVIDENCE_IMMUTABLE_ENABLED": "true", "AUDIT_LOG_ENABLED": "true"}),
            ):
                self._seed_rights(rights_dir)

                rec = evidence_engine.add_evidence_record(
                    kind="text",
                    source_type="manual_upload",
                    source_ref=str(sample_path),
                    actor_id="actor-1",
                    base_dir=str(base_dir),
                )

                updated = evidence_engine.update_evidence_record(
                    rec.evidence_id,
                    actor_id="actor-2",
                    source_ref=str(updated_path),
                    source_type="manual_upload",
                    base_dir=str(base_dir),
                )

            self.assertNotEqual(rec.evidence_id, updated.evidence_id)
            self.assertEqual(updated.supersedes_evidence_id, rec.evidence_id)
            original = evidence_engine.get_evidence_record(rec.evidence_id, base_dir=str(base_dir))
            self.assertIsNotNone(original)
            assert original is not None
            self.assertEqual(original.source_ref, str(sample_path))

            audit_records = self._read_jsonl(audit_path)
            actions = {record.get("action") for record in audit_records}
            self.assertIn("EVIDENCE_ADDED", actions)
            self.assertIn("EVIDENCE_VERSIONED", actions)

            audit_events_path = base_dir / "audit_events.jsonl"
            crud_events = self._read_jsonl(audit_events_path)
            created = [
                record
                for record in crud_events
                if record.get("entity_type") == "evidence" and record.get("action") == "create"
            ]
            self.assertGreaterEqual(len(created), 2)

    def test_approve_requires_in_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            rights_dir = base_dir / "rights"
            audit_path = base_dir / "audit.log"

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
            ):
                self._seed_rights(rights_dir)

                payload = self._base_notice_payload()
                notice = notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))

                in_review = notice_builder.submit_for_review(notice, actor_id="attorney-1")
                approved = notice_builder.approve_notice(in_review, "attorney-1")
                self.assertEqual(approved.state, "approved")


if __name__ == "__main__":
    unittest.main()
