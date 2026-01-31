"""Shared helpers for Postgres-backed integration tests."""

from __future__ import annotations

import os
import unittest
import uuid
from typing import Any, List, Optional

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:  # pragma: no cover - optional dependency for CI
    psycopg2 = None  # type: ignore[assignment]
    RealDictCursor = None  # type: ignore[assignment]

from engine import techlaw
from tests.fixtures import cleanup_db, ensure_schema, skip_if_db_unavailable


class TechLawIntegrationTestCase(unittest.TestCase):
    """Base class that skips when Postgres dependencies are unavailable."""

    def setUp(self) -> None:
        skip_if_db_unavailable()
        ensure_schema()
        cleanup_db()

    def tearDown(self) -> None:
        cleanup_db()

    def _connect(self) -> psycopg2.extensions.connection:
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            raise RuntimeError("DATABASE_URL is required for integration tests")
        if psycopg2 is None:
            raise RuntimeError("psycopg2 is required for integration tests")
        return psycopg2.connect(dsn)

    def _fetch_case_events(self, org_id: str, entity_type: str, entity_id: str) -> List[dict]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT *
                    FROM case_event
                    WHERE org_id = %s
                      AND entity_type = %s
                      AND entity_id = %s
                    ORDER BY created_at ASC
                    """,
                    (org_id, entity_type, entity_id),
                )
                return [dict(row) for row in cur.fetchall()]

    def _fetch_detection_event(self, detection_id: str) -> Optional[dict]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM detection_event WHERE id = %s", (detection_id,))
                row = cur.fetchone()
                return dict(row) if row else None

    def _fetch_detection_artifacts(self, detection_id: str) -> List[dict]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT *
                    FROM detection_artifact
                    WHERE detection_event_id = %s
                    ORDER BY created_at ASC
                    """,
                    (detection_id,),
                )
                return [dict(row) for row in cur.fetchall()]

    def _new_context(
        self, actor_prefix: str = "actor", org_prefix: str = "org"
    ) -> techlaw.RequestContext:
        org_id = f"{org_prefix}-{uuid.uuid4()}"
        actor_id = f"{actor_prefix}-{uuid.uuid4()}"
        ctx = techlaw.build_context(actor_id=actor_id, org_id=org_id)
        self.assertIsNotNone(ctx)
        return ctx

    def _insert_work(self, org_id: str) -> str:
        client_id = str(uuid.uuid4())
        matter_id = str(uuid.uuid4())
        work_id = str(uuid.uuid4())
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO clients (id, org_id, name, status)
                    VALUES (%s, %s, %s, 'active')
                    """,
                    (client_id, org_id, "integration-client"),
                )
                cur.execute(
                    """
                    INSERT INTO matters (id, org_id, client_id, title, status)
                    VALUES (%s, %s, %s, %s, 'open')
                    """,
                    (matter_id, org_id, client_id, "integration-matter"),
                )
                cur.execute(
                    """
                    INSERT INTO works (id, org_id, matter_id, title, work_type)
                    VALUES (%s, %s, %s, %s, 'video')
                    """,
                    (work_id, org_id, matter_id, "integration-work"),
                )
        return work_id

    def _fetch_match(self, match_id: str) -> Optional[dict]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM match WHERE id = %s", (match_id,))
                row = cur.fetchone()
                return dict(row) if row else None
