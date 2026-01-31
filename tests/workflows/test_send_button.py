"""Send button workflow tests."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import audit_logger, notice_store, send_button, send_button_store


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
                "constraints": {"rate_limit": {"max_per_day": 10}},
                "contact_email": email,
                "status": "active",
            }
        ],
    }
    with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)
    with (providers_dir / f"{provider_id}.json").open("w", encoding="utf-8") as handle:
        json.dump(payload["providers"][0], handle, sort_keys=True, ensure_ascii=True, indent=2)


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
            "adapter_id": "generic_email_v1",
            "provider_identifier": "case-123",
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


def _setup_base_dirs(base_dir: Path) -> None:
    (base_dir / "notices").mkdir(parents=True, exist_ok=True)
    (base_dir / "transmissions").mkdir(parents=True, exist_ok=True)
    (base_dir / "counter_notices").mkdir(parents=True, exist_ok=True)
    (base_dir / "post_send").mkdir(parents=True, exist_ok=True)


class TestSendButton(unittest.TestCase):
    def test_press_send_requires_approved_notice(self) -> None:
        notice_id = "notice-not-approved"
        provider_id = "provider-send"
        actor_id = "actor-send"
        notice = _build_notice(notice_id, provider_id, state="in_review")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                with self.assertRaises(ValueError):
                    send_button.press_send(notice_id, actor_id, base_dir=str(base_dir))

    def test_press_send_creates_outbox_and_returns_routing(self) -> None:
        notice_id = "notice-send"
        provider_id = "provider-send"
        actor_id = "actor-send"
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                payload = send_button.press_send(notice_id, actor_id, base_dir=str(base_dir))

            outbox_path = Path(payload["outbox_path"])
            self.assertTrue((outbox_path / "payload.json").exists())
            self.assertTrue((outbox_path / "review_packet.json").exists())
            self.assertTrue((outbox_path / "routing.json").exists())
            self.assertTrue((outbox_path / "instructions.txt").exists())

        routing = payload["routing"]
        self.assertEqual(routing["provider_id"], provider_id)
        self.assertEqual(routing["routed_method"], "email")
        self.assertEqual(routing["routed_destination"], "abuse@example.com")
        self.assertEqual(routing["provider_identifier"], "case-123")
        self.assertTrue(payload.get("payload_hash_sha256"))

    def test_confirm_send_marks_notice_sent_and_returns_confirmation(self) -> None:
        notice_id = "notice-confirm"
        provider_id = "provider-confirm"
        actor_id = "actor-confirm"
        receipt = {
            "type": "email",
            "sent_at": "2026-01-20T12:00:00Z",
            "message_id": "<msg-123@example.com>",
        }
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                intent_payload = send_button.press_send(
                    notice_id, actor_id, base_dir=str(base_dir)
                )
                before_notice = notice_store.load_notice(notice_id)
                final_payload = send_button.confirm_sent(
                    intent_payload["send_id"], actor_id, receipt, base_dir=str(base_dir)
                )
                stored_notice = notice_store.load_notice(notice_id)

            self.assertEqual(stored_notice["state"], "sent")
            self.assertEqual(final_payload["status"], "SEND_CONFIRMED")
            self.assertEqual(final_payload["notice_id"], notice_id)
            self.assertEqual(final_payload["provider_id"], provider_id)
            self.assertEqual(final_payload["routed_method"], "email")
            self.assertEqual(final_payload["routed_destination"], "abuse@example.com")
            self.assertEqual(final_payload["provider_identifier"], "case-123")
            self.assertEqual(final_payload["receipt_id"], "<msg-123@example.com>")
            self.assertTrue(final_payload.get("payload_hash_sha256"))

            self.assertEqual(
                notice_store._extract_core_fields(before_notice),
                notice_store._extract_core_fields(stored_notice),
            )

            with audit_path.open("r", encoding="utf-8") as handle:
                events = [json.loads(line) for line in handle if line.strip()]
            actions = {event.get("action") for event in events}
            self.assertIn("SEND_INTENT_CREATED", actions)
            self.assertIn("SEND_CONFIRMED", actions)

    def test_confirm_send_requires_queued_intent_and_approved_notice(self) -> None:
        notice_id = "notice-invalid-confirm"
        provider_id = "provider-invalid"
        actor_id = "actor-invalid"
        receipt = {"type": "email", "sent_at": "2026-01-20T12:00:00Z", "message_id": "x"}
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                intent_payload = send_button.press_send(
                    notice_id, actor_id, base_dir=str(base_dir)
                )
                send_button_store.update_intent_status(
                    intent_payload["send_id"], "confirmed", base_dir=str(base_dir)
                )
                with self.assertRaises(ValueError):
                    send_button.confirm_sent(
                        intent_payload["send_id"], actor_id, receipt, base_dir=str(base_dir)
                    )

    def test_confirm_send_requires_approved_notice(self) -> None:
        notice_id = "notice-not-approved-confirm"
        provider_id = "provider-not-approved"
        actor_id = "actor-not-approved"
        receipt = {"type": "email", "sent_at": "2026-01-20T12:00:00Z", "message_id": "x"}
        notice = _build_notice(notice_id, provider_id, state="in_review")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            outbox_dir = base_dir / "outbox" / "send-test"
            outbox_dir.mkdir(parents=True, exist_ok=True)
            intent = send_button.SendIntent(
                send_id="send-test",
                notice_id=notice_id,
                provider_id=provider_id,
                routed_method="email",
                routed_destination="abuse@example.com",
                payload_hash_sha256="hash",
                provider_identifier="case-123",
                created_at="2026-01-20T12:00:00Z",
                created_by=actor_id,
                status="queued",
                outbox_path=str(outbox_dir),
            )
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                send_button_store.create_intent(intent, base_dir=str(base_dir))
                with self.assertRaises(ValueError):
                    send_button.confirm_sent("send-test", actor_id, receipt, base_dir=str(base_dir))

    def test_press_send_blocks_duplicate_intent(self) -> None:
        notice_id = "notice-duplicate"
        provider_id = "provider-duplicate"
        actor_id = "actor-duplicate"
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                send_button.press_send(notice_id, actor_id, base_dir=str(base_dir))
                with self.assertRaisesRegex(
                    ValueError, "Open send intent already exists for notice"
                ):
                    send_button.press_send(notice_id, actor_id, base_dir=str(base_dir))

    def test_confirm_send_requires_existing_intent(self) -> None:
        notice_id = "notice-missing-intent"
        provider_id = "provider-missing-intent"
        actor_id = "actor-missing-intent"
        receipt = {"type": "email", "sent_at": "2026-01-20T12:00:00Z", "message_id": "x"}
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                with self.assertRaisesRegex(ValueError, "No send intent found for send_id"):
                    send_button.confirm_sent("missing-send", actor_id, receipt, base_dir=str(base_dir))

    def test_build_send_timeline_from_audit_log(self) -> None:
        notice_id = "notice-timeline"
        provider_id = "provider-timeline"
        actor_id = "actor-timeline"
        receipt = {
            "type": "email",
            "sent_at": "2026-01-20T12:00:00Z",
            "message_id": "<msg-456@example.com>",
        }
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            audit_path = base_dir / "audit.log"
            _setup_base_dirs(base_dir)
            _write_provider_index(base_dir, provider_id, "abuse@example.com")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                notice_store.save_notice(notice)
                intent_payload = send_button.press_send(
                    notice_id, actor_id, base_dir=str(base_dir)
                )
                send_button.confirm_sent(
                    intent_payload["send_id"], actor_id, receipt, base_dir=str(base_dir)
                )
                timeline = audit_logger.build_send_timeline(
                    notice_id, log_path=audit_path
                )

            actions = [entry.get("action") for entry in timeline]
            self.assertEqual(actions, ["SEND_INTENT_CREATED", "SEND_CONFIRMED"])
            for entry in timeline:
                self.assertEqual(entry.get("notice_id"), notice_id)
                self.assertEqual(entry.get("actor_id"), actor_id)
                self.assertEqual(entry.get("provider_id"), provider_id)
                self.assertTrue(entry.get("routed_destination"))
                self.assertTrue(entry.get("payload_hash_sha256"))
