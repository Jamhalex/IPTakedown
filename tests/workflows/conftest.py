"""Fixtures for workflow-level unit tests."""

from __future__ import annotations

import os

import pytest

from engine import techlaw

_DUMMY_DSN = "postgresql://postgres@127.0.0.1:1/iptakedown_test?sslmode=disable"


@pytest.fixture(autouse=True)
def _disable_techlaw_when_db_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    if not os.getenv("DATABASE_URL"):
        monkeypatch.setenv("DATABASE_URL", _DUMMY_DSN)
        # Unit workflow tests should not require a live DB.
        monkeypatch.setattr(techlaw, "is_enabled", lambda: False)
        monkeypatch.setattr(techlaw, "_DB_AVAILABLE", False, raising=False)
