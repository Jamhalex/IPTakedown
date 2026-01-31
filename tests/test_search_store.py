"""Unit tests for search store helpers."""

from __future__ import annotations

import hashlib
import json

from engine import search_store


def test_append_jsonl_and_sha256(tmp_path):
    path = tmp_path / "rights" / "search_runs.jsonl"
    search_store.append_jsonl(path, {"run_id": "run-1"})
    search_store.append_jsonl(path, {"run_id": "run-2"})

    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["run_id"] == "run-1"
    assert json.loads(lines[1])["run_id"] == "run-2"

    payload = {"b": 2, "a": 1}
    expected = hashlib.sha256(
        json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert search_store.sha256_json(payload) == expected
