"""Tests for repeat-infringer policy support (17 U.S.C. §512(i))."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from engine import notice_builder, notice_store, rights_registry
from tests.workflows.legal_assertions import canonical_legal_assertions


class TestRepeatInfringerPolicy(unittest.TestCase):
    def _seed_rights(self, rights_dir: Path) -> None:
        rights_dir.mkdir(parents=True, exist_ok=True)
        rights_registry.register_client(
            {
                "client_id": "client-repeat",
                "name": "Repeat Client",
                "contact_info": {"email": "client@example.com"},
                "status": "active",
            }
        )
        rights_registry.register_work(
            {
                "work_id": "work-repeat",
                "client_id": "client-repeat",
                "title": "Repeat Work",
                "type": "text",
                "identifiers": [{"type": "internal", "value": "R-1"}],
            }
        )
        rights_registry.register_authority(
            {
                "authority_id": "authority-repeat",
                "client_id": "client-repeat",
                "scope": {"action_types": ["takedown"], "all_works": True},
                "signed_at": "2026-01-01T00:00:00Z",
                "expires_at": "2030-01-01T00:00:00Z",
                "document_ref": "repeat.pdf",
            }
        )

    def _build_payload(self, notice_id: str) -> dict[str, Any]:
        return {
            "notice_id": notice_id,
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Repeat Work"],
            "infringing_locations": ["https://repeat.example.com/content"],
            "evidence_package": {"state": "locked", "lock_hash": "repeat-lock"},
            "provider_routing": {
                "provider_id": "provider-repeat",
                "resolution_status": "provider_confirmed",
                "adapter_id": "adapter-repeat",
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "legal_assertions": canonical_legal_assertions(),
            "state": "draft",
            "client_id": "client-repeat",
            "work_id": "work-repeat",
            "authority_id": "authority-repeat",
        }

    def test_repeat_infringer_threshold_records_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            base_dir = root / "data"
            rights_dir = base_dir / "rights"
            audit_log = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_log),
                patch("engine.notice_store._root_dir", return_value=root),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
            ):
                self._seed_rights(rights_dir)
                threshold = 3
                for idx in range(threshold - 1):
                    payload = self._build_payload(f"notice-{idx}")
                    notice = notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))
                    notice = notice_builder.submit_for_review(notice, actor_id="attorney-repeat")
                    approved = notice_builder.approve_notice(
                        notice, "attorney-repeat", base_dir=str(base_dir)
                    )
                    notice_store.save_notice(approved)
                payload = self._build_payload("notice-final")
                notice = notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))
                notice = notice_builder.submit_for_review(notice, actor_id="attorney-repeat")
                alerted = notice_builder.approve_notice(
                    notice, "attorney-repeat", base_dir=str(base_dir)
                )
                self.assertIsNotNone(alerted.repeat_infringer_alert)
                self.assertEqual(alerted.repeat_infringer_alert["count"], threshold)
                log_lines = audit_log.read_text(encoding="utf-8").splitlines()
                self.assertTrue(
                    any("REPEAT_INFRINGER_THRESHOLD_REACHED" in line for line in log_lines)
                )
