"""Adapter registry, payload, review packet, and export bundle tests."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from adapters.base.adapter_interface import AdapterResult
from adapters.email.generic_email_v1 import GenericEmailAdapter
from engine import adapter_selector, export_bundle, payload_builder, review_packet
from engine import notice_store, provider_registry
import engine.__main__ as engine_main


class TestAdapterSelection(unittest.TestCase):
    def test_adapter_selection_prefers_specific_over_generic(self) -> None:
        registry_payload = {
            "schema_version": "1.0.0",
            "generated_at": "2026-01-20T00:00:00Z",
            "adapters": [
                {
                    "adapter_id": "generic_email_v2",
                    "provider_id": None,
                    "method": "email",
                    "version": "2.0.0",
                    "deprecated": False,
                    "entrypoint": "adapters.email.generic_email_v1:GenericEmailAdapter",
                },
                {
                    "adapter_id": "provider_email_v1",
                    "provider_id": "provider-123",
                    "method": "email",
                    "version": "1.0.0",
                    "deprecated": False,
                    "entrypoint": "adapters.email.generic_email_v1:GenericEmailAdapter",
                },
                {
                    "adapter_id": "provider_email_v2",
                    "provider_id": "provider-123",
                    "method": "email",
                    "version": "1.1.0",
                    "deprecated": False,
                    "entrypoint": "adapters.email.generic_email_v1:GenericEmailAdapter",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            registry_path = Path(tmpdir) / "registry.json"
            with registry_path.open("w", encoding="utf-8") as handle:
                json.dump(registry_payload, handle, sort_keys=True, ensure_ascii=True, indent=2)
            with patch("engine.adapter_selector._registry_path", return_value=registry_path):
                record = adapter_selector.select_adapter("provider-123", "email")
        self.assertEqual(record["adapter_id"], "provider_email_v2")


class TestPayloadTransforms(unittest.TestCase):
    def test_payload_transform_log_non_empty(self) -> None:
        adapter = GenericEmailAdapter()
        notice = {
            "notice_id": "notice-1",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
        }
        provider = {
            "provider_id": "provider-123",
            "legal_name": "Provider",
            "submission_methods": ["email"],
            "constraints": {},
        }
        result = adapter.transform(notice, provider)
        self.assertTrue(result.transformation_log)

    def test_constraints_truncate_and_warn(self) -> None:
        adapter = GenericEmailAdapter()
        notice = {
            "notice_id": "notice-2",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work"],
            "infringing_locations": [
                "https://example.com/very/long/path/one",
                "https://example.com/very/long/path/two",
                "https://example.com/very/long/path/three",
            ],
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
        }
        provider = {
            "provider_id": "provider-123",
            "legal_name": "Provider",
            "submission_methods": ["email"],
            "constraints": {"max_text_length": 160},
        }
        result = adapter.transform(notice, provider)
        body = result.payload["body"]
        self.assertLessEqual(len(body), 160)
        self.assertTrue(any("max_text_length" in warning for warning in result.warnings))


class TestPreviewAndReviewPacket(unittest.TestCase):
    def _write_provider_index(self, base_dir: Path, provider_id: str, methods: list[str]) -> None:
        providers_dir = base_dir / "providers"
        providers_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0.0",
            "generated_at": "2026-01-20T00:00:00Z",
            "providers": [
                {
                    "provider_id": provider_id,
                    "legal_name": "Provider",
                    "domain_suffixes": ["example.com"],
                    "submission_methods": methods,
                    "constraints": {},
                    "status": "active",
                }
            ],
        }
        with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    def test_preview_mode_allowed_for_draft_and_audited(self) -> None:
        notice_id = "notice-preview"
        provider_id = "provider-123"
        actor_id = "actor-123"
        notice = {
            "notice_id": notice_id,
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {"state": "locked", "lock_hash": "hash"},
            "provider_routing": {"provider_id": provider_id, "resolution_status": "provider_confirmed"},
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "state": "draft",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            self._write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("sys.stdout", new_callable=io.StringIO),
            ):
                notice_store.save_notice(notice)
                exit_code = engine_main.main(
                    [
                        "engine",
                        "build-payload",
                        "--notice-id",
                        notice_id,
                        "--method",
                        "email",
                        "--preview",
                        "--actor-id",
                        actor_id,
                    ]
                )
            self.assertEqual(exit_code, 0)
            with audit_path.open("r", encoding="utf-8") as handle:
                lines = [json.loads(line) for line in handle if line.strip()]
            self.assertTrue(lines)
            self.assertEqual(lines[-1]["action"], "PAYLOAD_PREVIEWED")

    def test_non_preview_requires_official_or_approved(self) -> None:
        notice_id = "notice-non-preview"
        provider_id = "provider-123"
        notice = {
            "notice_id": notice_id,
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {"state": "locked", "lock_hash": "hash"},
            "provider_routing": {"provider_id": provider_id, "resolution_status": "provider_confirmed"},
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "state": "draft",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            self._write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
            ):
                notice_store.save_notice(notice)
                with self.assertRaises(ValueError):
                    payload_builder.build_payload_context(notice_id, "email", preview=False)

    def test_review_packet_includes_override_reason_when_present(self) -> None:
        notice = {
            "notice_id": "notice-override",
            "matter_id": "matter-1",
            "state": "official",
            "evidence_package": {"state": "locked", "lock_hash": "hash"},
            "provider_routing": {
                "provider_id": "provider-123",
                "resolution_status": "provider_ambiguous",
                "override": {"reason": "Reviewed by counsel."},
            },
        }
        provider = {"provider_id": "provider-123", "legal_name": "Provider"}
        adapter_result = AdapterResult(
            adapter_id="generic_email_v1",
            adapter_version="1.0.0",
            payload={},
            status="transformed",
            transformation_log=["log"],
        )
        packet = review_packet.build_review_packet(notice, provider, adapter_result, preview=False)
        self.assertEqual(packet["provider_routing"]["override_reason"], "Reviewed by counsel.")


class TestExportBundle(unittest.TestCase):
    def _write_provider_index(self, base_dir: Path, provider_id: str, methods: list[str]) -> None:
        providers_dir = base_dir / "providers"
        providers_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0.0",
            "generated_at": "2026-01-20T00:00:00Z",
            "providers": [
                {
                    "provider_id": provider_id,
                    "legal_name": "Provider",
                    "domain_suffixes": ["example.com"],
                    "submission_methods": methods,
                    "constraints": {},
                    "status": "active",
                }
            ],
        }
        with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    def test_export_bundle_creates_expected_files(self) -> None:
        notice_id = "notice-export"
        provider_id = "provider-123"
        actor_id = "actor-123"
        notice = {
            "notice_id": notice_id,
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {"state": "locked", "lock_hash": "hash"},
            "provider_routing": {"provider_id": provider_id, "resolution_status": "provider_confirmed"},
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "state": "official",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            exports_dir = base_dir / "exports"
            audit_path = base_dir / "audit.log"
            self._write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.export_bundle._exports_root", return_value=exports_dir),
            ):
                notice_store.save_notice(notice)
                with audit_path.open("w", encoding="utf-8") as handle:
                    handle.write(json.dumps({"notice_id": notice_id}) + "\n")
                output_dir = export_bundle.export_notice_bundle(
                    notice_id=notice_id, method="email", actor_id=actor_id, preview=False
                )
            bundle_path = Path(output_dir)
            expected = {
                "canonical_notice.json",
                "provider_payload.json",
                "review_packet.json",
                "evidence_manifest.json",
                "audit_excerpt.jsonl",
                "README.txt",
            }
            self.assertTrue(bundle_path.exists())
            self.assertTrue(expected.issubset({path.name for path in bundle_path.iterdir()}))


if __name__ == "__main__":
    unittest.main()
