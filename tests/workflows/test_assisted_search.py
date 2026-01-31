"""CLI smoke tests for assisted search."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestAssistedSearchCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tempdir.name)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        rights_dir = self.base_dir / "rights"
        rights_dir.mkdir(parents=True, exist_ok=True)
        repo_rights = Path(__file__).resolve().parents[2] / "data" / "rights"
        for entry in repo_rights.glob("*.json"):
            shutil.copy(entry, rights_dir / entry.name)
        (self.base_dir / "audit.log").touch()

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [__import__("sys").executable, "-m", "engine", *args],
            capture_output=True,
            text=True,
        )

    def test_import_results(self) -> None:
        results = [
            {"url": "https://example.com/one"},
            {"url": "https://example.com/two"},
            {"url": "https://another.com/path"},
        ]
        proc = self._run(
            [
                "assisted-search",
                "--query",
                "infringement",
                "--results-json",
                json.dumps(results),
                "--actor-id",
                "actor-search",
                "--base-dir",
                str(self.base_dir),
            ]
        )
        self.assertEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["query"], "infringement")
        self.assertEqual(payload["imported_count"], 3)
        self.assertEqual(len(payload["discovery_item_ids"]), 3)
        self.assertTrue(payload["top_domains"])
        from engine import discovery

        items = discovery.list_discovery_items(base_dir=str(self.base_dir))
        self.assertEqual(len(items), 3)

    def test_empty_query(self) -> None:
        results = [{"url": "https://example.com"}]
        proc = self._run(
            [
                "assisted-search",
                "--query",
                "",
                "--results-json",
                json.dumps(results),
                "--actor-id",
                "actor-search",
                "--base-dir",
                str(self.base_dir),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        error = json.loads(proc.stdout)
        self.assertEqual(error["code"], "VALIDATION_ERROR")

    def test_invalid_results_json(self) -> None:
        proc = self._run(
            [
                "assisted-search",
                "--query",
                "test",
                "--results-json",
                "not-a-json",
                "--actor-id",
                "actor-search",
                "--base-dir",
                str(self.base_dir),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        error = json.loads(proc.stdout)
        self.assertEqual(error["code"], "VALIDATION_ERROR")

    def test_missing_url(self) -> None:
        results = [{"title": "missing url"}]
        proc = self._run(
            [
                "assisted-search",
                "--query",
                "test",
                "--results-json",
                json.dumps(results),
                "--actor-id",
                "actor-search",
                "--base-dir",
                str(self.base_dir),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        error = json.loads(proc.stdout)
        self.assertEqual(error["code"], "VALIDATION_ERROR")
