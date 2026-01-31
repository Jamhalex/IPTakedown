"""Audit event append-only logging tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import evidence_engine, notice_store


class TestAuditEvents(unittest.TestCase):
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

    def _minimal_notice(self, notice_id: str) -> dict:
        return {
            "notice_id": notice_id,
            "state": "draft",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Example Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {
                "state": "locked",
                "lock_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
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
            "matter_id": "matter-1",
            "client_id": "client-1",
            "work_id": "work-1",
            "authority_id": "authority-1",
        }

    def test_notice_save_appends_audit_event_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)
            audit_events_path = base_dir / "audit_events.jsonl"

            with patch.dict(os.environ, {"AUDIT_LOG_ENABLED": "true"}):
                with patch("engine.notice_store._notices_dir", return_value=notices_dir):
                    notice_store.save_notice(self._minimal_notice("notice-1"))

            records = self._read_jsonl(audit_events_path)
            self.assertTrue(
                any(
                    record.get("entity_type") == "notice"
                    and record.get("action") == "create"
                    for record in records
                )
            )

    def test_evidence_add_appends_audit_event_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            base_dir.mkdir(parents=True, exist_ok=True)
            audit_events_path = base_dir / "audit_events.jsonl"
            source_path = base_dir / "evidence" / "example.txt"
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_text("evidence", encoding="utf-8")

            with patch.dict(os.environ, {"AUDIT_LOG_ENABLED": "true"}):
                evidence_engine.add_evidence_record(
                    kind="text",
                    source_type="manual_paste",
                    source_ref=str(source_path),
                    actor_id="actor-1",
                    base_dir=str(base_dir),
                )

            records = self._read_jsonl(audit_events_path)
            self.assertTrue(
                any(
                    record.get("entity_type") == "evidence"
                    and record.get("action") == "create"
                    for record in records
                )
            )

    def test_audit_failure_does_not_block_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            notices_dir = base_dir / "notices"
            notices_dir.mkdir(parents=True, exist_ok=True)

            with patch.dict(os.environ, {"AUDIT_LOG_ENABLED": "true"}):
                with patch("engine.notice_store._notices_dir", return_value=notices_dir):
                    with patch("engine.audit_events._append_jsonl", side_effect=RuntimeError("boom")):
                        with self.assertLogs("engine.audit_events", level="WARNING"):
                            notice_store.save_notice(self._minimal_notice("notice-2"))
