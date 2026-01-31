"""Unit tests for Hunter promotion gates and lock logs."""

from __future__ import annotations

from pathlib import Path

from ui.app import _append_lock_record, _promotion_gate


def test_promotion_gate_requires_standing_and_note():
    client = {"standing_verified": False}
    allowed, reason = _promotion_gate(client, "This is a long enough note.")
    assert allowed is False
    assert "Standing" in reason

    client = {"standing_verified": True}
    allowed, reason = _promotion_gate(client, "Too short")
    assert allowed is False
    assert "20" in reason

    allowed, reason = _promotion_gate(client, "Attorney note with sufficient length.")
    assert allowed is True
    assert reason == ""


def test_lock_log_append_only(tmp_path):
    data_dir = tmp_path / "data"
    record_a = _append_lock_record(data_dir, "search_run", "run-1", "Sergio")
    record_b = _append_lock_record(data_dir, "search_run", "run-2", "Sergio")
    locks_path = Path(data_dir) / "rights" / "locks.jsonl"
    lines = locks_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert record_a["entity_id"] == "run-1"
    assert record_b["entity_id"] == "run-2"
