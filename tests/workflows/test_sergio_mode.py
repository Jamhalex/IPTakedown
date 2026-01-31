"""CLI tests for Sergio Mode summaries."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import engine.__main__ as engine_main
from engine import notice_store


def _seed_authority(base_dir: Path, authority_id: str) -> None:
    rights_dir = base_dir / "rights"
    rights_dir.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "authority_id": authority_id,
            "client_id": "client-1",
            "scope": {"action_types": ["takedown"], "all_works": True},
            "signed_at": "2026-01-01T00:00:00Z",
            "document_ref": "contract.pdf",
            "expires_at": "2099-01-01T00:00:00Z",
        }
    ]
    with (rights_dir / "authorities.json").open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _save_notice(base_dir: Path, notice: dict) -> None:
    notices_dir = base_dir / "notices"
    notices_dir.mkdir(parents=True, exist_ok=True)
    with patch("engine.notice_store._notices_dir", return_value=notices_dir):
        notice_store.save_notice(notice)


def _write_audit_log(base_dir: Path, notice_id: str) -> None:
    audit_path = base_dir / "audit.log"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "timestamp": "2026-01-20T00:00:00Z",
        "actor_id": "actor-serial",
        "action": "NOTICE_REVIEWED",
        "before": {},
        "after": {"notice_id": notice_id},
        "meta": {"notice_id": notice_id},
    }
    with audit_path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


class TestSergioModeCLI(unittest.TestCase):
    def _run(self, args: list[str]) -> tuple[int, str]:
        with patch("sys.stdout", new_callable=io.StringIO) as buffer:
            exit_code = engine_main.main(["engine", *args])
            output = buffer.getvalue().strip()
        return exit_code, output

    def _patch_dependencies(self):
        stack = ExitStack()
        stack.enter_context(
            patch(
                "engine.sergio_mode.readiness_check.run_readiness_check",
                return_value={"status": "PASS", "findings": []},
            )
        )
        stack.enter_context(
            patch(
                "engine.sergio_mode.evidence_engine.verify_locked",
                return_value=True,
            )
        )
        stack.enter_context(
            patch(
                "engine.sergio_mode.evidence_engine.is_locked",
                return_value=True,
            )
        )
        return stack

    def test_draft_notice_moves_to_review(self) -> None:
        notice_id = "notice-draft"
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _seed_authority(base_dir, "authority-1")
            _write_audit_log(base_dir, notice_id)
            notice = {
                "notice_id": notice_id,
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/page"],
                "evidence_package": {"state": "locked", "lock_hash": "hash", "evidence_ids": ["evidence-1"]},
                "provider_routing": {"provider_id": "provider-1"},
                "statements": {"good_faith_belief": True, "accuracy_and_authority_under_penalty_of_perjury": True},
                "state": "draft",
                "client_id": "client-1",
                "work_id": "work-1",
                "authority_id": "authority-1",
            }
            _save_notice(base_dir, notice)
            with self._patch_dependencies():
                exit_code, output = self._run(
                    [
                        "sergio-status",
                        "--notice-id",
                        notice_id,
                        "--actor-id",
                        "actor-1",
                        "--base-dir",
                        str(base_dir),
                    ]
                )
        self.assertEqual(exit_code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["next_action"], "move_to_review")
        self.assertTrue(payload["timeline"])
        self.assertEqual(
            output,
            json.dumps(payload, sort_keys=True, ensure_ascii=True),
        )

    def test_approved_notice_pushes_press_send(self) -> None:
        notice_id = "notice-approved"
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _seed_authority(base_dir, "authority-2")
            _write_audit_log(base_dir, notice_id)
            notice = {
                "notice_id": notice_id,
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash", "evidence_ids": ["evidence-1"]},
                "provider_routing": {
                    "provider_id": "provider-send",
                    "routed_method": "email",
                    "routed_destination": "abuse@example.com",
                },
                "statements": {"good_faith_belief": True, "accuracy_and_authority_under_penalty_of_perjury": True},
                "state": "approved",
                "client_id": "client-1",
                "work_id": "work-1",
                "authority_id": "authority-2",
            }
            _save_notice(base_dir, notice)
            with self._patch_dependencies():
                exit_code, output = self._run(
                    [
                        "sergio-status",
                        "--notice-id",
                        notice_id,
                        "--actor-id",
                        "actor-2",
                        "--base-dir",
                        str(base_dir),
                    ]
                )
        self.assertEqual(exit_code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["next_action"], "press_send")
        self.assertEqual(payload["routing_summary"]["provider_id"], "provider-send")
        self.assertEqual(payload["send_intent_status"], None)
        self.assertEqual(payload["readiness"]["status"], "PASS")

    def test_approved_notice_with_intent_confirms_send(self) -> None:
        notice_id = "notice-intent"
        send_id = "send-intent"
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _seed_authority(base_dir, "authority-3")
            _write_audit_log(base_dir, notice_id)
            notice = {
                "notice_id": notice_id,
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash", "evidence_ids": ["evidence-1"]},
                "provider_routing": {"provider_id": "provider-send"},
                "statements": {"good_faith_belief": True, "accuracy_and_authority_under_penalty_of_perjury": True},
                "state": "approved",
                "client_id": "client-1",
                "work_id": "work-1",
                "authority_id": "authority-3",
            }
            _save_notice(base_dir, notice)
            sends_dir = base_dir / "sends"
            sends_dir.mkdir(parents=True, exist_ok=True)
            intent_payload = {
                "send_id": send_id,
                "notice_id": notice_id,
                "status": "queued",
                "routed_method": "email",
                "routed_destination": "abuse@example.com",
                "payload_hash_sha256": "hash",
            }
            with (sends_dir / f"{send_id}.json").open("w", encoding="utf-8") as handle:
                json.dump(intent_payload, handle, sort_keys=True, ensure_ascii=True, indent=2)
            with self._patch_dependencies():
                exit_code, output = self._run(
                    [
                        "sergio-status",
                        "--notice-id",
                        notice_id,
                        "--actor-id",
                        "actor-3",
                        "--base-dir",
                        str(base_dir),
                    ]
                )
        self.assertEqual(exit_code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["next_action"], "confirm_send")
        self.assertEqual(payload["send_intent_status"]["status"], "queued")

    def test_sent_notice_reports_done(self) -> None:
        notice_id = "notice-sent"
        send_id = "send-sent"
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            _seed_authority(base_dir, "authority-4")
            _write_audit_log(base_dir, notice_id)
            notice = {
                "notice_id": notice_id,
                "claim_type": "copyright_infringement",
                "copyrighted_works": ["Work"],
                "infringing_locations": ["https://example.com/infringe"],
                "evidence_package": {"state": "locked", "lock_hash": "hash", "evidence_ids": ["evidence-1"]},
                "provider_routing": {"provider_id": "provider-send"},
                "statements": {"good_faith_belief": True, "accuracy_and_authority_under_penalty_of_perjury": True},
                "state": "sent",
                "client_id": "client-1",
                "work_id": "work-1",
                "authority_id": "authority-4",
            }
            _save_notice(base_dir, notice)
            sends_dir = base_dir / "sends"
            sends_dir.mkdir(parents=True, exist_ok=True)
            intent_payload = {
                "send_id": send_id,
                "notice_id": notice_id,
                "status": "confirmed",
                "routed_method": "email",
                "routed_destination": "abuse@example.com",
                "payload_hash_sha256": "hash",
            }
            with (sends_dir / f"{send_id}__confirmed.json").open("w", encoding="utf-8") as handle:
                json.dump(intent_payload, handle, sort_keys=True, ensure_ascii=True, indent=2)
            with self._patch_dependencies():
                exit_code, output = self._run(
                    [
                        "sergio-status",
                        "--notice-id",
                        notice_id,
                        "--actor-id",
                        "actor-4",
                        "--base-dir",
                        str(base_dir),
                    ]
                )
        self.assertEqual(exit_code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["next_action"], "done")
        self.assertEqual(payload["send_intent_status"]["status"], "confirmed")


if __name__ == "__main__":
    unittest.main()
