"""Shared test fixtures for integration and HTTP API coverage."""

from __future__ import annotations

import os
import secrets
import uuid
from pathlib import Path
from typing import Tuple

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency for local runs
    psycopg2 = None  # type: ignore[assignment]

from urllib.parse import urlparse

from app.auth.api_keys import sha256_hex


def _skip_integration(reason: str) -> None:
    import pytest

    pytest.skip(reason, allow_module_level=True)


def _dsn() -> str:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        _skip_integration("DATABASE_URL not set; skipping integration tests")
        raise RuntimeError("DATABASE_URL must be set to a reachable Postgres DSN.")
    return dsn


def _schema_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "db" / "schema"


def skip_if_db_unavailable() -> None:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        _skip_integration("DATABASE_URL not set; skipping integration tests")
    if psycopg2 is None:
        _skip_integration("psycopg2 is required for integration tests")
    try:
        assert_db_connectivity()
    except RuntimeError:
        _skip_integration("DATABASE_URL unreachable; skipping integration tests")


def assert_db_connectivity() -> None:
    """Connect to DATABASE_URL and run a trivial query."""
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")
    dsn = _dsn()
    try:
        with psycopg2.connect(dsn, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
    except Exception as exc:
        host, port = _dsn_host_port(dsn)
        target = f"{host}:{port}" if host or port else "unknown host"
        raise RuntimeError(
            f"DATABASE_URL must be set to a reachable Postgres DSN. "
            f"Failed to connect to {target}."
        ) from exc


def ensure_schema(conn=None) -> None:
    """Apply schema files when bootstrapping a fresh Postgres database."""
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")
    assert_db_connectivity()
    close_conn = False
    if conn is None:
        conn = psycopg2.connect(_dsn())
        close_conn = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.orgs')")
            has_orgs = cur.fetchone()[0] is not None
            cur.execute("SELECT to_regclass('public.detection_event')")
            has_detection = cur.fetchone()[0] is not None
        conn.commit()
        if not has_orgs:
            _apply_schema_files(conn, only="0001_init.sql")
        if not has_detection:
            # detection_event is created in 0002, so re-check for safety
            _apply_schema_files(conn, only="0002_detection_normalization.sql")
        _apply_schema_files(conn, only="0003_techlaw_slice1.sql")
        _apply_schema_files(conn, only="0004_api_keys.sql")
        _apply_schema_files(conn, only="0005_audit_events_append_only.sql")
        _apply_schema_files(conn, only="0006_case_links_expand.sql")
        _apply_schema_files(conn, only="0007_review_decisions_expand.sql")
        _apply_schema_files(conn, only="0008_legal_actions_attorney_approvals.sql")
        _apply_schema_files(conn, only="0009_deadlines.sql")
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.role_assignments')")
            if cur.fetchone()[0] is None:
                raise RuntimeError(
                    "Schema bootstrap failed: role_assignments missing after 0003_techlaw_slice1.sql"
                )
            cur.execute("SELECT to_regclass('public.api_keys')")
            if cur.fetchone()[0] is None:
                raise RuntimeError(
                    "Schema bootstrap failed: api_keys missing after 0004_api_keys.sql"
                )
    finally:
        if close_conn:
            conn.close()


def _apply_schema_files(conn, only: str | None = None) -> None:
    schema_dir = _schema_dir()
    sql_files = sorted(path for path in schema_dir.glob("*.sql"))
    if only:
        sql_files = [path for path in sql_files if path.name == only]
    if not sql_files:
        return
    original_autocommit = conn.autocommit
    conn.autocommit = True
    try:
        for path in sql_files:
            sql = path.read_text(encoding="utf-8")
            rollback_marker = "\n-- rollback"
            if rollback_marker in sql:
                sql = sql.split(rollback_marker, 1)[0].rstrip() + "\n"
            with conn.cursor() as cur:
                cur.execute(sql)
    finally:
        conn.autocommit = original_autocommit


def make_org_actor_apikey() -> Tuple[str, str, str]:
    """Create org, actor, and API key; returns (org_id, actor_id, raw_key)."""
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")
    ensure_schema()
    org_id = str(uuid.uuid4())
    actor_id = str(uuid.uuid4())
    api_key_id = str(uuid.uuid4())
    raw_key = secrets.token_urlsafe(32)
    key_hash = sha256_hex(raw_key)
    with psycopg2.connect(_dsn()) as conn:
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
                (actor_id, org_id, f"actor-{actor_id[:8]}", "human"),
            )
            cur.execute(
                """
                INSERT INTO api_keys (id, org_id, actor_id, name, key_hash, scope, is_active)
                VALUES (%s, %s, %s, %s, %s, %s, true)
                """,
                (api_key_id, org_id, actor_id, "test-key", key_hash, "write"),
            )
    return org_id, actor_id, raw_key


def cleanup_db(conn=None) -> None:
    """Truncate TechLaw tables between integration tests."""
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")
    close_conn = False
    if conn is None:
        conn = psycopg2.connect(_dsn())
        close_conn = True
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                TRUNCATE TABLE
                  attorney_approvals,
                  legal_actions,
                  review_decisions,
                  case_targets,
                  case_works,
                  infringement_targets,
                  cases,
                  case_event,
                  detection_artifact,
                  match,
                  detection_event,
                  api_keys,
                  role_assignments,
                  works,
                  matters,
                  clients,
                  actors,
                  orgs
                CASCADE
                """
            )
        conn.commit()
    finally:
        if close_conn:
            conn.close()


def _dsn_host_port(dsn: str) -> tuple[str, str]:
    if "://" in dsn:
        parsed = urlparse(dsn)
        host = parsed.hostname or ""
        port = str(parsed.port or "")
        return host, port
    host = ""
    port = ""
    for part in dsn.split():
        if part.startswith("host="):
            host = part.split("=", 1)[1]
        elif part.startswith("port="):
            port = part.split("=", 1)[1]
    return host, port
