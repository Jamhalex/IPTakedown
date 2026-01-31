"""Rights registry validation tests."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import notice_builder, rights_registry
from tests.workflows.legal_assertions import canonical_legal_assertions


class TestRightsRegistry(unittest.TestCase):
    def _seed_registry(self, base_dir: Path, expires_at: str) -> None:
        rights_dir = base_dir / "rights"
        rights_dir.mkdir(parents=True, exist_ok=True)
        with patch("engine.rights_registry._rights_dir", return_value=rights_dir):
            rights_registry.register_client(
                {
                    "client_id": "client-100",
                    "name": "Client",
                    "contact_info": {"email": "client@example.com"},
                    "status": "active",
                }
            )
            rights_registry.register_work(
                {
                    "work_id": "work-100",
                    "client_id": "client-100",
                    "title": "Work",
                    "type": "video",
                    "identifiers": ["id-100"],
                }
            )
            rights_registry.register_authority(
                {
                    "authority_id": "authority-100",
                    "client_id": "client-100",
                    "scope": {"action_types": ["takedown"], "work_ids": ["work-100"]},
                    "signed_at": "2026-01-01T00:00:00Z",
                    "expires_at": expires_at,
                    "document_ref": "doc-100",
                }
            )

    def test_invalid_authority_blocks_notice_creation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            self._seed_registry(base_dir, expires_at="2099-01-01T00:00:00Z")
            input_payload = {
                "notice_id": "notice-invalid-auth",
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash"},
                "provider_routing": {
                    "resolution_status": "provider_confirmed",
                    "adapter_id": "adapter_stub_v1",
                },
                "statements": {
                    "good_faith_belief": True,
                    "accuracy_and_authority_under_penalty_of_perjury": True,
                },
                "legal_assertions": canonical_legal_assertions(),
                "state": "draft",
                "client_id": "client-100",
                "work_id": "work-100",
                "authority_id": "authority-does-not-exist",
            }
            with patch("engine.rights_registry._rights_dir", return_value=base_dir / "rights"):
                with self.assertRaises(ValueError):
                    notice_builder.build_canonical_notice(input_payload)

    def test_expired_authority_fails_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            self._seed_registry(base_dir, expires_at="2000-01-01T00:00:00Z")
            with patch("engine.rights_registry._rights_dir", return_value=base_dir / "rights"):
                result = rights_registry.validate_authority(
                    "client-100", "work-100", "takedown"
                )
            self.assertEqual(result["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
