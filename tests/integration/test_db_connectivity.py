"""Connectivity smoke test for DATABASE_URL."""

from __future__ import annotations

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from tests.fixtures import assert_db_connectivity


def test_database_connectivity() -> None:
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")
    assert_db_connectivity()
