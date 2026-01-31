import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from engine import audit_logger, evidence_engine, notice_builder, provider_registry
from engine import provider_resolution, rights_registry
from engine import notice_store, payload_builder
from tests.workflows.legal_assertions import canonical_legal_assertions


def _write_provider_index(base_dir: Path, providers: list[dict]) -> None:
    providers_dir = base_dir / "providers"
    providers_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1.0.0",
        "generated_at": "2026-01-20T00:00:00Z",
        "providers": providers,
    }
    with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


class TestProviderOverride(unittest.TestCase):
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

    def _create_locked_evidence(self, base_dir: Path) -> str:
        sample_path = base_dir / "sample.txt"
        sample_path.write_text("hello evidence", encoding="utf-8")

        rec = evidence_engine.add_evidence_record(
            kind="text",
            source_type="manual_upload",
            source_ref=str(sample_path),
            actor_id="actor-1",
            base_dir=str(base_dir),
        )
        evidence_engine.lock_evidence(rec.evidence_id, actor_id="actor-1", base_dir=str(base_dir))
        return rec.evidence_id

    def _base_notice_payload(self, routing: dict, evidence_id: str) -> dict:
        return {
            "notice_id": "notice-1",
            "state": "draft",
            "client_id": "client-1",
            "work_id": "work-1",
            "authority_id": "auth-1",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work One"],
            "infringing_locations": ["https://sub.example.com/bad"],
            "evidence_package": {
                "state": "locked",
                "lock_hash": "lock-1",
                "evidence_ids": [evidence_id],
                "item_hashes": [],
            },
            "provider_routing": dict(routing),
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "legal_assertions": canonical_legal_assertions(),
        }

    def _providers(self) -> list[dict]:
        return [
            {
                "provider_id": "provider-1",
                "legal_name": "Example Provider",
                "domain_suffixes": ["example.com"],
                "submission_methods": ["email"],
                "constraints": {},
                "status": "active",
                "contact_email": "dmca@example.com",
            },
            {
                "provider_id": "provider-2",
                "legal_name": "Sub Example",
                "domain_suffixes": ["sub.example.com"],
                "submission_methods": ["email"],
                "constraints": {},
                "status": "active",
                "contact_email": "dmca-sub@example.com",
            },
        ]

    def test_override_allows_payload_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            audit_path = base_dir / "audit.log"
            rights_dir = base_dir / "rights"
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, self._providers())

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.provider_resolution._registry_dir", return_value=base_dir / "providers"),
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
            ):
                self._seed_rights(rights_dir)
                evidence_id = self._create_locked_evidence(base_dir)

                resolution = provider_resolution.resolve_provider(
                    "https://sub.example.com/bad"
                )
                override = provider_resolution.build_override_record(
                    actor_id="attorney-1",
                    reason="Reviewed by counsel.",
                    selected_provider_id="provider-2",
                    selected_submission_method="email",
                )
                routing = provider_resolution.apply_manual_override(resolution, override)

                payload = self._base_notice_payload(routing, evidence_id)
                notice = notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))
                notice = notice_builder.submit_for_review(notice, actor_id="attorney-1")
                notice = notice_builder.approve_notice(
                    notice, "attorney-1", base_dir=str(base_dir)
                )
                notice_store.save_notice(notice)

                provider = provider_registry.load_provider(routing.get("provider_id"))
                payload_dict = payload_builder.build_payload(
                    notice, provider, actor_id="system", base_dir=str(base_dir)
                )

                self.assertIsInstance(payload_dict, dict)
                self.assertIn("subject", payload_dict)
                self.assertIn("to", payload_dict)

    def test_override_metadata_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            audit_path = base_dir / "audit.log"
            rights_dir = base_dir / "rights"
            _write_provider_index(base_dir, self._providers())

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
                patch("engine.provider_resolution._registry_dir", return_value=base_dir / "providers"),
            ):
                self._seed_rights(rights_dir)
                evidence_id = self._create_locked_evidence(base_dir)

                resolution = provider_resolution.resolve_provider(
                    "https://sub.example.com/bad"
                )
                override = provider_resolution.build_override_record(
                    actor_id="attorney-1",
                    reason="Reviewed by counsel.",
                    selected_provider_id="provider-2",
                    selected_submission_method="email",
                )
                routing = provider_resolution.apply_manual_override(resolution, override)

                payload = self._base_notice_payload(routing, evidence_id)
                notice = notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))

                self.assertIn("override", notice.provider_routing)
                self.assertEqual(
                    notice.provider_routing["override"]["selected_provider_id"],
                    "provider-2",
                )

    def test_payload_build_rejects_unapproved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            audit_path = base_dir / "audit.log"
            rights_dir = base_dir / "rights"
            _write_provider_index(base_dir, self._providers())

            with (
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.rights_registry._rights_dir", return_value=rights_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.provider_resolution._registry_dir", return_value=base_dir / "providers"),
            ):
                self._seed_rights(rights_dir)
                evidence_id = self._create_locked_evidence(base_dir)

                resolution = provider_resolution.resolve_provider(
                    "https://sub.example.com/bad"
                )
                override = provider_resolution.build_override_record(
                    actor_id="attorney-1",
                    reason="Reviewed by counsel.",
                    selected_provider_id="provider-2",
                    selected_submission_method="email",
                )
                routing = provider_resolution.apply_manual_override(resolution, override)

                payload = self._base_notice_payload(routing, evidence_id)
                notice = notice_builder.build_canonical_notice(payload, base_dir=str(base_dir))

                provider = provider_registry.load_provider(routing.get("provider_id"))
                with self.assertRaises(ValueError):
                    payload_builder.build_payload(
                        notice, provider, actor_id="system", base_dir=str(base_dir)
                    )


if __name__ == "__main__":
    unittest.main()
