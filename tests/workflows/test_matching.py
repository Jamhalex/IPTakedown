"""Matching engine workflow tests."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine import discovery, matching
import engine.__main__ as engine_main


class TestMatchingEngine(unittest.TestCase):
    def _write_json(self, path: Path, payload: object) -> None:
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    def _seed_rights(self, base_dir: Path) -> None:
        rights_dir = base_dir / "rights"
        rights_dir.mkdir(parents=True, exist_ok=True)
        clients = [{"client_id": "client-1", "name": "Client"}]
        works = [
            {
                "work_id": "work-1",
                "client_id": "client-1",
                "title": "Example Work",
                "type": "video",
                "identifiers": ["ABC123"],
                "metadata": {
                    "official_domains": ["example.com"],
                    "official_urls": ["https://example.com/content/abc123"],
                },
            }
        ]
        self._write_json(rights_dir / "clients.json", clients)
        self._write_json(rights_dir / "works.json", works)

    def test_compute_match_appends_result_and_audits(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            self._seed_rights(base_dir)

            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                item = discovery.DiscoveryItem(
                    source="manual",
                    url="https://example.com/content/abc123?ref=ABC123",
                    metadata={"title": "Example Work Trailer"},
                    discovered_by="actor-1",
                )
                created_item = discovery.add_discovery_item(item, base_dir=str(base_dir))
                result = matching.compute_match(
                    work_id="work-1",
                    item_id=created_item.item_id,
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )

            results_path = base_dir / "matching" / "results.jsonl"
            records = results_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(records), 1)

            audit_records = audit_path.read_text(encoding="utf-8").splitlines()
            actions = {json.loads(line).get("action") for line in audit_records}
            self.assertIn("MATCH_COMPUTED", actions)

            self.assertGreaterEqual(result.score, 0.0)
            self.assertLessEqual(result.score, 1.0)
            self.assertTrue(result.signals.get("available_signals"))

    def test_compute_match_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            self._seed_rights(base_dir)

            item = discovery.DiscoveryItem(
                source="manual",
                url="https://example.com/content/abc123?ref=ABC123",
                metadata={"title": "Example Work Trailer"},
                discovered_by="actor-1",
            )
            created_item = discovery.add_discovery_item(item, base_dir=str(base_dir))

            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                first = matching.compute_match(
                    work_id="work-1",
                    item_id=created_item.item_id,
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )
                second = matching.compute_match(
                    work_id="work-1",
                    item_id=created_item.item_id,
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )

            self.assertEqual(first.pair_id, second.pair_id)
            self.assertEqual(first.score, second.score)
            self.assertEqual(first.signals, second.signals)
            self.assertEqual(first.revision, 1)
            self.assertEqual(second.revision, 2)

    def test_mark_match_status_appends_revision_and_audits(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            self._seed_rights(base_dir)

            item = discovery.DiscoveryItem(
                source="manual",
                url="https://example.com/content/abc123?ref=ABC123",
                metadata={"title": "Example Work Trailer"},
                discovered_by="actor-1",
            )
            created_item = discovery.add_discovery_item(item, base_dir=str(base_dir))

            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                computed = matching.compute_match(
                    work_id="work-1",
                    item_id=created_item.item_id,
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )
                updated = matching.mark_match_status(
                    pair_id=computed.pair_id,
                    new_status="reviewed",
                    actor_id="actor-2",
                    reason="Reviewed by counsel.",
                    base_dir=str(base_dir),
                )

            results_path = base_dir / "matching" / "results.jsonl"
            records = results_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(records), 2)
            self.assertEqual(updated.status, "reviewed")

            audit_records = audit_path.read_text(encoding="utf-8").splitlines()
            actions = {json.loads(line).get("action") for line in audit_records}
            self.assertIn("MATCH_STATUS_CHANGED", actions)

    def test_rebuild_index_creates_index_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            audit_path = base_dir / "audit.log"
            base_dir.mkdir(parents=True, exist_ok=True)
            self._seed_rights(base_dir)

            second_work = {
                "work_id": "work-2",
                "client_id": "client-1",
                "title": "Second Work",
                "type": "audio",
                "identifiers": ["XYZ999"],
            }
            works_path = base_dir / "rights" / "works.json"
            works = json.loads(works_path.read_text(encoding="utf-8"))
            works.append(second_work)
            self._write_json(works_path, works)

            item_one = discovery.DiscoveryItem(
                source="manual",
                url="https://example.com/content/abc123?ref=ABC123",
                metadata={"title": "Example Work Trailer"},
                discovered_by="actor-1",
            )
            item_two = discovery.DiscoveryItem(
                source="manual",
                url="https://example.com/content/xyz999?ref=XYZ999",
                metadata={"title": "Second Work Preview"},
                discovered_by="actor-1",
            )
            created_one = discovery.add_discovery_item(item_one, base_dir=str(base_dir))
            created_two = discovery.add_discovery_item(item_two, base_dir=str(base_dir))

            with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                first = matching.compute_match(
                    work_id="work-1",
                    item_id=created_one.item_id,
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )
                matching.compute_match(
                    work_id="work-2",
                    item_id=created_two.item_id,
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )
                summary = matching.rebuild_match_index(base_dir=str(base_dir))

            index_path = Path(summary["index_path"])
            self.assertTrue(index_path.exists())
            payload = json.loads(index_path.read_text(encoding="utf-8"))
            self.assertIn(first.pair_id, payload)

    def test_fail_closed_on_missing_work_or_item(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir) / "data"
            base_dir.mkdir(parents=True, exist_ok=True)
            with self.assertRaises(ValueError):
                matching.compute_match(
                    work_id="missing",
                    item_id="missing",
                    base_dir=str(base_dir),
                    actor_id="actor-1",
                )

    def test_cli_outputs_json_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            data_dir = base_dir / "data"
            audit_path = data_dir / "audit.log"
            data_dir.mkdir(parents=True, exist_ok=True)
            self._seed_rights(data_dir)

            item = discovery.DiscoveryItem(
                source="manual",
                url="https://example.com/content/abc123?ref=ABC123",
                metadata={"title": "Example Work Trailer"},
                discovered_by="actor-1",
            )
            created_item = discovery.add_discovery_item(item, base_dir=str(data_dir))

            current_dir = os.getcwd()
            os.chdir(base_dir)
            try:
                with patch("engine.audit_logger._audit_log_path", return_value=audit_path):
                    with patch("sys.stdout", new_callable=io.StringIO) as buffer:
                        exit_code = engine_main.main(
                            [
                                "engine",
                                "compute-match",
                                "--work-id",
                                "work-1",
                                "--item-id",
                                created_item.item_id,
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
                                "list-matches",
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
