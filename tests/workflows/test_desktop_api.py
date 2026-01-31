"""Smoke tests for the desktop engine API wrappers."""

from __future__ import annotations

import shutil
import tempfile
import unittest
import uuid
from pathlib import Path

from app import engine_api
from engine import evidence_engine
from tests.workflows.legal_assertions import canonical_legal_assertions


@unittest.skipUnless(
    getattr(engine_api, "ENGINE_API_AVAILABLE", False),
    "Flask is required for desktop UI smoke tests",
)
class TestDesktopAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tempdir.name)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        for subdir in (
            "rights",
            "discovery",
            "matching",
            "evidence",
            "notices",
            "sends",
            "outbox",
            "transmissions",
            "counter_notices",
            "post_send",
        ):
            (self.base_dir / subdir).mkdir(parents=True, exist_ok=True)
        repo_root = Path(__file__).resolve().parents[2]
        rights_src = repo_root / "data" / "rights"
        target_dir = self.base_dir / "rights"
        for record in rights_src.glob("*.json"):
            shutil.copy(record, target_dir / record.name)
        (self.base_dir / "audit.log").touch()
        engine_api.configure_engine(str(self.base_dir))
        self.actor_id = "desktop-test"

    def tearDown(self) -> None:
        engine_api.reset_engine()
        self.tempdir.cleanup()

    def test_desktop_flow(self) -> None:
        clients = engine_api.list_clients()
        self.assertTrue(clients)
        client_id = clients[0]["client_id"]
        works = engine_api.list_works()
        self.assertTrue(works)
        work = works[0]
        work_id = work["work_id"]
        authorities = engine_api.list_authorities()
        self.assertTrue(authorities)
        authority_id = authorities[0]["authority_id"]

        dashboard = engine_api.ops_dashboard()
        self.assertIn("counts", dashboard)

        discovery_payload = engine_api.add_discovery(
            "https://example.com/desktop",
            self.actor_id,
            client_id=client_id,
            matter_id=None,
        )
        self.assertTrue(discovery_payload["items"])
        item = discovery_payload["items"][0]
        item_id = item["item_id"]
        discovery_list = engine_api.list_discovery()
        self.assertIn(item_id, {entry["item_id"] for entry in discovery_list})

        match = engine_api.compute_match(work_id, item_id, self.actor_id)
        pair_id = match["pair_id"]
        matches = engine_api.list_matches()
        self.assertTrue(any(record["pair_id"] == pair_id for record in matches))
        engine_api.set_match_status(pair_id, "reviewed", self.actor_id, reason="desktop test")

        evidence_path = self.base_dir / "evidence.txt"
        evidence_path.write_text("demo evidence", encoding="utf-8")
        evidence = engine_api.evidence_add_record(
            kind="text",
            source_type="manual_upload",
            source_ref=str(evidence_path),
            actor_id=self.actor_id,
            client_id=client_id,
            work_id=work_id,
        )
        locked = engine_api.evidence_lock(evidence["evidence_id"], self.actor_id, reason="lock for UI")
        self.assertTrue(locked["locked"])
        evidence_engine.rebuild_evidence_index(base_dir=str(self.base_dir))

        notice_payload = {
            "notice_id": str(uuid.uuid4()),
            "claim_type": "copyright_infringement",
            "copyrighted_works": [work.get("title") or work_id],
            "infringing_locations": ["https://example.com/desktop"],
            "evidence_package": {
                "state": "locked",
                "lock_hash": locked.get("record_hash") or "",
                "evidence_ids": [locked["evidence_id"]],
            },
            "provider_routing": {
                "provider_id": "google",
                "adapter_id": "generic_email_v1",
                "resolution_status": "provider_confirmed",
                "method": "email",
                "provider_identifier": "desktop-ui",
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "legal_assertions": canonical_legal_assertions(),
            "client_id": client_id,
            "work_id": work_id,
            "authority_id": authority_id,
        }
        built = engine_api.notice_build_draft(notice_payload, self.actor_id)
        notice_id = built["notice"]["notice_id"]
        engine_api.notice_submit_review(notice_id, self.actor_id)
        engine_api.notice_approve(notice_id, self.actor_id)

        send_payload = engine_api.press_send(notice_id, self.actor_id)
        self.assertIn("send_id", send_payload)
        receipt = {"type": "manual", "sent_at": "2026-01-01T00:00:00Z"}
        confirmation = engine_api.confirm_send(send_payload["send_id"], self.actor_id, receipt)
        self.assertEqual(confirmation["status"], "SEND_CONFIRMED")

        timeline = engine_api.audit_timeline(notice_id=notice_id)
        self.assertTrue(timeline)
        timeline2 = engine_api.audit_timeline(send_id=send_payload["send_id"])
        self.assertTrue(timeline2)
