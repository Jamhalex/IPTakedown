"""Send flow convenience layer tests."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import notice_store, outbox, send_flow, transmission_store
import engine.__main__ as engine_main


def _write_provider_index(base_dir: Path, provider_id: str, email: str) -> None:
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
                "submission_methods": ["email"],
                "constraints": {},
                "contact_email": email,
                "status": "active",
            }
        ],
    }
    with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _build_notice(notice_id: str, provider_id: str, state: str) -> dict:
    return {
        "notice_id": notice_id,
        "claim_type": "copyright_infringement",
        "copyrighted_works": ["Work"],
        "infringing_locations": ["https://example.com/infringe"],
        "evidence_package": {"state": "locked", "lock_hash": "hash"},
        "provider_routing": {
            "provider_id": provider_id,
            "resolution_status": "provider_confirmed",
            "adapter_id": "adapter_stub_v1",
        },
        "statements": {
            "good_faith_belief": True,
            "accuracy_and_authority_under_penalty_of_perjury": True,
        },
        "state": state,
        "client_id": "client-001",
        "work_id": "work-001",
        "authority_id": "authority-001",
    }


class TestSendFlow(unittest.TestCase):
    def test_send_intent_creates_job_and_returns_required_fields(self) -> None:
        notice_id = "notice-send-intent"
        provider_id = "provider-send"
        actor_id = "actor-send"
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            audit_path = base_dir / "audit.log"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                payload = send_flow.queue_or_resume_send(notice_id, "email", actor_id)
        required_keys = {
            "notice_id",
            "job_id",
            "provider_id",
            "method",
            "routed_destination",
            "adapter",
            "payload_hash_sha256",
            "warnings",
            "override_reason",
            "outbox_path",
            "next_steps",
            "state_snapshot",
        }
        self.assertTrue(required_keys.issubset(payload.keys()))
        self.assertTrue(payload["routed_destination"])

    def test_send_intent_reuses_existing_active_job(self) -> None:
        notice_id = "notice-reuse"
        provider_id = "provider-reuse"
        actor_id = "actor-reuse"
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            audit_path = base_dir / "audit.log"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                first = send_flow.queue_or_resume_send(notice_id, "email", actor_id)
                second = send_flow.queue_or_resume_send(notice_id, "email", actor_id)
                self.assertEqual(first["job_id"], second["job_id"])
                with audit_path.open("r", encoding="utf-8") as handle:
                    events = [json.loads(line) for line in handle if line.strip()]
            actions = {event.get("action") for event in events}
            self.assertIn("SEND_FLOW_RESUMED", actions)

    def test_send_confirm_returns_final_payload_and_marks_sent(self) -> None:
        notice_id = "notice-confirm"
        provider_id = "provider-confirm"
        actor_id = "actor-confirm"
        notice = _build_notice(notice_id, provider_id, state="approved")
        receipt = {
            "type": "email",
            "sent_at": "2026-01-20T12:00:00Z",
            "message_id": "<msg-123@example.com>",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            audit_path = base_dir / "audit.log"
            receipt_path = base_dir / "receipt.json"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                job_id, _ = outbox.queue_transmission(notice_id, "email", actor_id)
                final_payload = send_flow.attach_receipt_and_confirm(
                    job_id, str(receipt_path), actor_id
                )
                stored_job = transmission_store.load_job(job_id)
                stored_notice = notice_store.load_notice(notice_id)
        self.assertEqual(final_payload["status"], "SENT_CONFIRMED")
        self.assertEqual(stored_job["state"], "completed")
        self.assertEqual(stored_notice["state"], "sent")

    def test_send_intent_fail_closed_when_not_approved(self) -> None:
        notice_id = "notice-not-approved"
        provider_id = "provider-not-approved"
        actor_id = "actor-not-approved"
        notice = _build_notice(notice_id, provider_id, state="in_review")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._notices_dir", return_value=notices_dir):
                notice_store.save_notice(notice)
                with self.assertRaises(ValueError):
                    send_flow.queue_or_resume_send(notice_id, "email", actor_id)

    def test_output_is_json_only(self) -> None:
        notice_id = "notice-cli"
        provider_id = "provider-cli"
        actor_id = "actor-cli"
        notice = _build_notice(notice_id, provider_id, state="approved")
        receipt = {
            "type": "email",
            "sent_at": "2026-01-20T12:00:00Z",
            "message_id": "<msg-123@example.com>",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            audit_path = base_dir / "audit.log"
            receipt_path = base_dir / "receipt.json"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("sys.stdout", new_callable=io.StringIO) as stdout,
            ):
                notice_store.save_notice(notice)
                exit_code = engine_main.main(
                    [
                        "engine",
                        "send-intent",
                        "--notice-id",
                        notice_id,
                        "--method",
                        "email",
                        "--actor-id",
                        actor_id,
                    ]
                )
                self.assertEqual(exit_code, 0)
                output = stdout.getvalue().strip()
                payload = json.loads(output)
                job_id = payload["job_id"]
                stdout.truncate(0)
                stdout.seek(0)

                exit_code = engine_main.main(
                    [
                        "engine",
                        "send-confirm",
                        "--job-id",
                        job_id,
                        "--receipt",
                        str(receipt_path),
                        "--actor-id",
                        actor_id,
                    ]
                )
                self.assertEqual(exit_code, 0)
                output = stdout.getvalue().strip()
                payload = json.loads(output)
                self.assertEqual(payload["status"], "SENT_CONFIRMED")


if __name__ == "__main__":
    unittest.main()
