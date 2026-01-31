"""Referential integrity checks for case linking tables."""

from __future__ import annotations

import uuid

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from tests.fixtures import cleanup_db, ensure_schema, _dsn


def test_case_link_foreign_keys() -> None:
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")

    ensure_schema()

    org_id = str(uuid.uuid4())
    actor_id = str(uuid.uuid4())
    client_id = str(uuid.uuid4())
    matter_id = str(uuid.uuid4())
    work_id = str(uuid.uuid4())
    case_id = str(uuid.uuid4())
    target_id = str(uuid.uuid4())

    with psycopg2.connect(_dsn()) as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO orgs (id, name) VALUES (%s, %s)",
                    (org_id, f"org-{org_id[:8]}"),
                )
                cur.execute(
                    """
                    INSERT INTO actors (id, org_id, display_name, actor_type)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (actor_id, org_id, f"actor-{actor_id[:8]}", "staff"),
                )
                cur.execute(
                    "INSERT INTO clients (id, org_id, name, status) VALUES (%s, %s, %s, %s)",
                    (client_id, org_id, "Client", "active"),
                )
                cur.execute(
                    """
                    INSERT INTO matters (id, org_id, client_id, title, status)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (matter_id, org_id, client_id, "Matter", "open"),
                )
                cur.execute(
                    """
                    INSERT INTO works (id, org_id, matter_id, title, work_type)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (work_id, org_id, matter_id, "Work", "image"),
                )
                cur.execute(
                    """
                    INSERT INTO cases (id, org_id, matter_id, external_ref, title, status)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (case_id, org_id, matter_id, "notice-1", "Case", "open"),
                )
                cur.execute(
                    """
                    INSERT INTO infringement_targets (id, org_id, target_type, locator)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (target_id, org_id, "url", "https://example.com"),
                )
                cur.execute(
                    """
                    INSERT INTO case_works (id, org_id, case_id, work_id, evidence_id)
                    VALUES (gen_random_uuid(), %s, %s, %s, %s)
                    """,
                    (org_id, case_id, work_id, None),
                )
                cur.execute(
                    """
                    INSERT INTO case_targets (id, org_id, case_id, target_id)
                    VALUES (gen_random_uuid(), %s, %s, %s)
                    """,
                    (org_id, case_id, target_id),
                )
                conn.commit()

                bad_work_id = str(uuid.uuid4())
                raised = False
                try:
                    cur.execute(
                        """
                        INSERT INTO case_works (id, org_id, case_id, work_id, evidence_id)
                        VALUES (gen_random_uuid(), %s, %s, %s, %s)
                        """,
                        (org_id, case_id, bad_work_id, None),
                    )
                    conn.commit()
                except psycopg2.IntegrityError:
                    conn.rollback()
                    raised = True
                assert raised, "Expected FK violation for case_works.work_id"

                bad_target_id = str(uuid.uuid4())
                raised = False
                try:
                    cur.execute(
                        """
                        INSERT INTO case_targets (id, org_id, case_id, target_id)
                        VALUES (gen_random_uuid(), %s, %s, %s)
                        """,
                        (org_id, case_id, bad_target_id),
                    )
                    conn.commit()
                except psycopg2.IntegrityError:
                    conn.rollback()
                    raised = True
                assert raised, "Expected FK violation for case_targets.target_id"
        finally:
            cleanup_db(conn=conn)
