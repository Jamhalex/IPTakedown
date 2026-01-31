"""Transmission outbox, receipts, and post-send observation tests."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import notice_store, outbox, post_send, transmission_store
from engine import transmission


def _write_provider_index(
    base_dir: Path, provider_id: str, methods: list[str], constraints: dict | None = None
) -> None:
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
                "constraints": constraints or {},
                "status": "active",
            }
        ],
    }
    with (providers_dir / "index.json").open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _build_notice(
    notice_id: str, provider_id: str, state: str, routing_status: str = "provider_confirmed"
) -> dict:
    return {
        "notice_id": notice_id,
        "claim_type": "copyright_infringement",
        "copyrighted_works": ["Work"],
        "infringing_locations": ["https://example.com/infringe"],
        "evidence_package": {"state": "locked", "lock_hash": "hash"},
        "provider_routing": {
            "provider_id": provider_id,
            "resolution_status": routing_status,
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


class TestTransmissionWorkflow(unittest.TestCase):
    def test_queue_requires_approved_notice(self) -> None:
        notice_id = "notice-queue-state"
        provider_id = "provider-queue-state"
        actor_id = "actor-queue"
        notice = _build_notice(notice_id, provider_id, state="official")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
            ):
                notice_store.save_notice(notice)
                with self.assertRaises(ValueError):
                    outbox.queue_transmission(notice_id, "email", actor_id)

    def test_queue_fails_if_provider_ambiguous_without_override(self) -> None:
        notice_id = "notice-ambiguous"
        provider_id = "provider-ambiguous"
        actor_id = "actor-ambiguous"
        notice = _build_notice(
            notice_id, provider_id, state="approved", routing_status="provider_ambiguous"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
            ):
                notice_store.save_notice(notice)
                with self.assertRaises(ValueError):
                    outbox.queue_transmission(notice_id, "email", actor_id)

    def test_outbox_creates_expected_files(self) -> None:
        notice_id = "notice-outbox"
        provider_id = "provider-outbox"
        actor_id = "actor-outbox"
        notice = _build_notice(notice_id, provider_id, state="approved")
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
            ):
                notice_store.save_notice(notice)
                job_id, outbox_path = outbox.queue_transmission(notice_id, "email", actor_id)
            outbox_path = Path(outbox_path)
            self.assertTrue((outbox_path / "provider_payload.json").exists())
            self.assertTrue((outbox_path / "review_packet.json").exists())
            self.assertTrue((outbox_path / "instructions.txt").exists())
            self.assertTrue((outbox_path / "notice.eml").exists())
            self.assertTrue(job_id)

    def test_attach_receipt_marks_job_completed_and_notice_sent(self) -> None:
        notice_id = "notice-receipt"
        provider_id = "provider-receipt"
        actor_id = "actor-receipt"
        notice = _build_notice(notice_id, provider_id, state="approved")
        receipt = {
            "type": "email",
            "sent_at": "2026-01-20T12:00:00Z",
            "message_id": "<msg-123@example.com>",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, ["email"])
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
            ):
                notice_store.save_notice(notice)
                job_id, _ = outbox.queue_transmission(notice_id, "email", actor_id)
                transmission.attach_receipt(job_id, receipt, actor_id)
                stored_job = transmission_store.load_job(job_id)
                stored_notice = notice_store.load_notice(notice_id)
        self.assertEqual(stored_job["state"], "completed")
        self.assertEqual(stored_notice["state"], "sent")

    def test_rate_limit_blocks_when_exceeded(self) -> None:
        notice_id = "notice-rate-limit"
        provider_id = "provider-rate"
        actor_id = "actor-rate"
        notice = _build_notice(notice_id, provider_id, state="approved")
        constraints = {"rate_limit": {"max_per_hour": 1}}
        fixed_now = datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            notices_dir = base_dir / "notices"
            transmissions_dir = base_dir / "transmissions"
            outbox_dir = base_dir / "outbox"
            notices_dir.mkdir(parents=True, exist_ok=True)
            transmissions_dir.mkdir(parents=True, exist_ok=True)
            _write_provider_index(base_dir, provider_id, ["email"], constraints=constraints)
            seed_event = {
                "timestamp": "2026-01-20T11:30:00+00:00",
                "actor_id": "seed",
                "action": "TRANSMISSION_JOB_CREATED",
                "before": {},
                "after": {"job_id": "job-seed"},
                "meta": {"provider_id": provider_id, "method": "email"},
            }
            with audit_path.open("w", encoding="utf-8") as handle:
                handle.write(json.dumps(seed_event, sort_keys=True, ensure_ascii=True))
                handle.write("\n")
            with (
                patch("engine.notice_store._notices_dir", return_value=notices_dir),
                patch("engine.provider_registry._registry_dir", return_value=base_dir / "providers"),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                patch("engine.transmission_store._transmissions_dir", return_value=transmissions_dir),
                patch("engine.outbox._outbox_root", return_value=outbox_dir),
                patch("engine.outbox._now_utc", return_value=fixed_now),
            ):
                notice_store.save_notice(notice)
                with self.assertRaises(ValueError):
                    outbox.queue_transmission(notice_id, "email", actor_id)

    def test_post_send_observation_append_only(self) -> None:
        notice_id = "notice-post-send"
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            audit_path = base_dir / "audit.log"
            post_send_dir = base_dir / "post_send"
            post_send_dir.mkdir(parents=True, exist_ok=True)
            with (
                patch("engine.post_send._post_send_dir", return_value=post_send_dir),
                patch("engine.audit_logger._audit_log_path", return_value=audit_path),
            ):
                post_send.record_observation(
                    notice_id=notice_id,
                    url="https://example.com/infringe",
                    observed_status="removed",
                    observed_at="2026-01-20T12:00:00Z",
                    actor_id="actor-1",
                )
                post_send.record_observation(
                    notice_id=notice_id,
                    url="https://example.com/infringe",
                    observed_status="still_live",
                    observed_at="2026-01-21T12:00:00Z",
                    actor_id="actor-2",
                )
            lines = (post_send_dir / f"{notice_id}.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
            self.assertEqual(len(lines), 2)


if __name__ == "__main__":
    unittest.main()
