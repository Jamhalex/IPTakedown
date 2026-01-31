"""CLI tests for web hunter intake."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import engine.__main__ as engine_main
from engine import discovery, evidence_engine


def _seed_rights(base_dir: Path) -> None:
    rights_dir = base_dir / "rights"
    rights_dir.mkdir(parents=True, exist_ok=True)
    clients = [
        {
            "client_id": "client-1",
            "name": "Client One",
            "contact_info": {"email": "client@example.com"},
            "status": "active",
        }
    ]
    matters = [
        {
            "matter_id": "matter-1",
            "client_id": "client-1",
            "description": "Test matter",
            "opened_at": "2026-01-01T00:00:00Z",
            "status": "active",
        }
    ]
    works = [
        {
            "work_id": "work-1",
            "client_id": "client-1",
            "title": "Work One",
            "type": "image",
            "identifiers": [{"type": "internal", "value": "W-1"}],
        }
    ]
    mapping = {"clients": clients, "matters": matters, "works": works}
    for name, records in mapping.items():
        path = rights_dir / f"{name}.json"
        with path.open("w", encoding="utf-8") as handle:
            json.dump(records, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _fake_fetch(seed_url: str, timeout: int = 10) -> tuple[str, str]:
    html = (
        f'<html><body>'
        f'<a href="https://found.example.com/alpha?seed={seed_url}">Alpha</a>'
        f'<a href="https://found.example.com/beta">Beta</a>'
        f'</body></html>'
    )
    return html, seed_url


class TestWebHunterCLI(unittest.TestCase):
    def _run(self, args: list[str]) -> tuple[int, str]:
        with patch("sys.stdout", new_callable=io.StringIO) as buffer:
            exit_code = engine_main.main(["engine", *args])
            output = buffer.getvalue().strip()
        return exit_code, output

    def test_web_hunt_capture(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            paste_path = base_dir / "paste.txt"
            paste_path.write_text(
                "Noise https://example.com/one http://example.org/two and example.net",
                encoding="utf-8",
            )

            exit_code, output = self._run(
                [
                    "web-hunt",
                    "--query",
                    "test-query",
                    "--paste-file",
                    str(paste_path),
                    "--actor-id",
                    "actor-1",
                    "--base-dir",
                    str(base_dir),
                ]
            )

            self.assertEqual(exit_code, 0)
            payload = json.loads(output)
            self.assertEqual(output, json.dumps(payload, sort_keys=True, ensure_ascii=True))
            self.assertTrue(payload["evidence_id"])
            self.assertEqual(payload["url_count"], 3)
            self.assertEqual(len(payload["discovery_item_ids"]), 3)
            self.assertTrue(payload["top_domains"])
            self.assertTrue(
                evidence_engine.verify_locked(
                    [payload["evidence_id"]], base_dir=str(base_dir)
                )
            )

    def test_missing_paste_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            exit_code, output = self._run(
                [
                    "web-hunt",
                    "--query",
                    "test-query",
                    "--actor-id",
                    "actor-1",
                    "--base-dir",
                    str(base_dir),
                ]
            )
            self.assertEqual(exit_code, 2)
            payload = json.loads(output)
            self.assertEqual(payload["code"], "VALIDATION_ERROR")
            self.assertEqual(output, json.dumps(payload, sort_keys=True, ensure_ascii=True))

    def test_empty_paste_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            paste_path = base_dir / "paste.txt"
            paste_path.write_text("", encoding="utf-8")

            exit_code, output = self._run(
                [
                    "web-hunt",
                    "--query",
                    "test-query",
                    "--paste-file",
                    str(paste_path),
                    "--actor-id",
                    "actor-1",
                    "--base-dir",
                    str(base_dir),
                ]
            )
            self.assertEqual(exit_code, 2)
            payload = json.loads(output)
        self.assertEqual(payload["code"], "VALIDATION_ERROR")
        self.assertEqual(output, json.dumps(payload, sort_keys=True, ensure_ascii=True))


class TestWebHunterJobCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tempdir.name)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        _seed_rights(self.base_dir)
        self.audit_path = self.base_dir / "audit.log"

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _run(self, args: list[str]) -> tuple[int, str]:
        with patch("sys.stdout", new_callable=io.StringIO) as buffer:
            exit_code = engine_main.main(["engine", *args])
            output = buffer.getvalue().strip()
        return exit_code, output

    def _run_hunter(
        self,
        extra_flags: list[str],
        base_seed: str = "https://seed.example.com/start",
    ) -> dict:
        args = [
            "web-hunt-run",
            "--work-id",
            "work-1",
            "--matter-id",
            "matter-1",
            "--client-id",
            "client-1",
            "--actor-id",
            "actor-1",
            "--seed-url",
            base_seed,
            "--base-dir",
            str(self.base_dir),
        ]
        args.extend(extra_flags)
        with patch("engine.audit_logger._audit_log_path", return_value=self.audit_path):
            with patch("engine.web_hunter._fetch_seed_html", side_effect=_fake_fetch):
                exit_code, output = self._run(args)
        self.assertEqual(exit_code, 0)
        return json.loads(output)

    def test_web_hunt_run_creates_discovery_and_evidence(self) -> None:
        payload = self._run_hunter(["--query-term", "alpha"])
        self.assertEqual(payload["hits_count"], 2)
        self.assertEqual(payload["deduped_count"], 0)
        self.assertEqual(len(payload["created_discovery_ids"]), 2)
        items = discovery.list_discovery_items(base_dir=str(self.base_dir))
        self.assertEqual(len(items), 2)
        records = evidence_engine.list_evidence(base_dir=str(self.base_dir))
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertTrue(record.sha256)
        locked = evidence_engine.verify_locked(
            payload["created_evidence_ids"], base_dir=str(self.base_dir)
        )
        self.assertFalse(locked)
        with self.audit_path.open("r", encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        actions = {event.get("action") for event in events}
        self.assertIn("HUNTER_JOB_CREATED", actions)
        self.assertIn("HUNTER_JOB_COMPLETED", actions)

    def test_web_hunt_run_respects_dedup(self) -> None:
        args = [
            "web-hunt-run",
            "--work-id",
            "work-1",
            "--matter-id",
            "matter-1",
            "--client-id",
            "client-1",
            "--actor-id",
            "actor-1",
            "--seed-url",
            "https://seed.example.com/start",
            "--base-dir",
            str(self.base_dir),
        ]
        with patch("engine.audit_logger._audit_log_path", return_value=self.audit_path):
            with patch("engine.web_hunter._fetch_seed_html", side_effect=_fake_fetch):
                exit_code_first, output_first = self._run(args)
                self.assertEqual(exit_code_first, 0)
                exit_code_second, output_second = self._run(args)
                self.assertEqual(exit_code_second, 0)
        payload_second = json.loads(output_second)
        self.assertEqual(payload_second["created_discovery_ids"], [])
        self.assertGreater(payload_second["deduped_count"], 0)
        items = discovery.list_discovery_items(base_dir=str(self.base_dir))
        self.assertEqual(len(items), 2)
        with self.audit_path.open("r", encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        self.assertTrue(any(event.get("action") == "HUNTER_DEDUP_SKIPPED" for event in events))

    def test_web_hunt_run_auto_lock_evidence(self) -> None:
        payload = self._run_hunter(["--query-term", "alpha", "--auto-lock-evidence"])
        self.assertTrue(payload["created_evidence_ids"])
        locked = evidence_engine.verify_locked(
            payload["created_evidence_ids"], base_dir=str(self.base_dir)
        )
        self.assertTrue(locked)

if __name__ == "__main__":
    unittest.main()
