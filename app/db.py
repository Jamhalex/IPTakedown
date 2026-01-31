from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Sequence

try:
    from psycopg2 import connect
    from psycopg2.extras import RealDictCursor
except ImportError:  # pragma: no cover - optional dependency
    connect = None  # type: ignore[assignment]
    RealDictCursor = None  # type: ignore[assignment]


def _dsn() -> str:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL must be set to a reachable Postgres DSN.")
    return dsn


def _connect():
    if connect is None:
        raise RuntimeError("psycopg2 is not installed. Database access is unavailable.")
    return connect(_dsn())


def fetch_all(sql: str, params: Optional[Sequence[Any]] = None) -> List[Dict[str, Any]]:
    """Return all rows from a query using RealDictCursor."""
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params or ())
            rows = cur.fetchall()
            return [dict(row) for row in rows]


def fetch_one(sql: str, params: Optional[Sequence[Any]] = None) -> Optional[Dict[str, Any]]:
    """Return a single row or None."""
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params or ())
            row = cur.fetchone()
            return dict(row) if row else None
