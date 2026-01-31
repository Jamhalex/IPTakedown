"""Discovery engine workflow tests."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import discovery, rights_registry
import engine.__main__ as engine_main


class TestDiscoveryEngine(unittest.TestCase):
    def _read_jsonl(self, path: Path) -> list[dict]:
        records = []
        if not path.exists():
            return records
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                records.append(json.loads(line))
        return records

    def test_add_discovery_item_appends_jsonl_and_audits(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                item = discovery.DiscoveryItem(
                    source="manual",
                    url="https://Example.com/path#frag",
                    discovered_by="actor-1",
                )
                created = discovery.add_discovery_item(item, base_dir=str(base_dir))

            items_path = base_dir / "discovery" / "items.jsonl"
            records = self._read_jsonl(items_path)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["item_id"], created.item_id)

            audit_records = self._read_jsonl(audit_path)
            actions = {record.get("action") for record in audit_records}
            self.assertIn("DISCOVERY_ADDED", actions)

    def test_mark_status_appends_new_record_and_audits(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                item = discovery.DiscoveryItem(
                    source="client_tip",
                    url="https://example.com/alpha",
                    discovered_by="actor-1",
                )
                created = discovery.add_discovery_item(item, base_dir=str(base_dir))
                updated = discovery.mark_discovery_status(
                    created.item_id,
                    "in_review",
                    "actor-2",
                    reason="Initial review started.",
                    base_dir=str(base_dir),
                )

            items_path = base_dir / "discovery" / "items.jsonl"
            records = self._read_jsonl(items_path)
            self.assertEqual(len(records), 2)
            self.assertEqual({record["item_id"] for record in records}, {created.item_id})
            self.assertEqual(updated.status, "in_review")

            audit_records = self._read_jsonl(audit_path)
            status_events = [
                record
                for record in audit_records
                if record.get("action") == "DISCOVERY_STATUS_CHANGED"
            ]
            self.assertTrue(status_events)
            event = status_events[-1]
            self.assertEqual(event["meta"]["from_status"], "discovered")
            self.assertEqual(event["meta"]["to_status"], "in_review")

    def test_rebuild_index_creates_index_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                item_one = discovery.DiscoveryItem(
                    source="manual",
                    url="https://example.com/one",
                    discovered_by="actor-1",
                )
                item_two = discovery.DiscoveryItem(
                    source="manual",
                    url="https://example.com/two",
                    discovered_by="actor-1",
                )
                created_one = discovery.add_discovery_item(item_one, base_dir=str(base_dir))
                discovery.add_discovery_item(item_two, base_dir=str(base_dir))
                discovery.mark_discovery_status(
                    created_one.item_id,
                    "linked",
                    "actor-2",
                    base_dir=str(base_dir),
                )
                summary = discovery.rebuild_discovery_index(base_dir=str(base_dir))

            index_path = Path(summary["index_path"])
            self.assertTrue(index_path.exists())
            with index_path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            self.assertIn(created_one.item_id, payload)
            self.assertEqual(payload[created_one.item_id]["status"], "linked")

    def test_client_id_validation_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            rights_dir = base_dir / "rights"
            base_dir.mkdir(parents=True, exist_ok=True)
            with patch("engine.rights_registry._rights_dir", return_value=rights_dir):
                item = discovery.DiscoveryItem(
                    source="manual",
                    url="https://example.com/closed",
                    client_id="client-missing",
                    discovered_by="actor-1",
                )
                with self.assertRaises(ValueError):
                    discovery.add_discovery_item(item, base_dir=str(base_dir))

    def test_cli_outputs_json_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            data_dir = base_dir / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            audit_path = data_dir / "audit.log"
            current_dir = os.getcwd()
            os.chdir(base_dir)
            try:
                with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                    with patch("sys.stdout", new_callable=io.StringIO) as buffer:
                        exit_code = engine_main.main(
                            [
                                "engine",
                                "add-discovery",
                                "--url",
                                "https://example.com/path#frag",
                                "--source",
                                "manual",
                                "--actor-id",
                                "actor-1",
                            ]
                        )
                    self.assertEqual(exit_code, 0)
                    output = buffer.getvalue().strip()
                    parsed = json.loads(output)
                    self.assertEqual(
                        output,
                        json.dumps(parsed, sort_keys=True, ensure_ascii=True),
                    )

                    with patch("sys.stdout", new_callable=io.StringIO) as buffer:
                        exit_code = engine_main.main(
                            [
                                "engine",
                                "list-discovery",
                            ]
                        )
                    self.assertEqual(exit_code, 0)
                    output = buffer.getvalue().strip()
                    parsed = json.loads(output)
                    self.assertIsInstance(parsed, list)
                    self.assertEqual(
                        output,
                        json.dumps(parsed, sort_keys=True, ensure_ascii=True),
                    )
            finally:
                os.chdir(current_dir)


if __name__ == "__main__":
    unittest.main()
