"""Shared TechLaw normalization helpers (org + audit + detection/match spine)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None
    RealDictCursor = None

from engine import audit_events
ACTOR_NAMESPACE = uuid.UUID("2b6f5c2e-1f09-4daa-8d54-9dfdd4a3e8ab")
ORG_NAMESPACE = uuid.UUID("a8d7fc3e-77de-48e6-8a95-27f8c14e7f47")
DEFAULT_ACTOR_KEY = os.getenv("TECHLAW_DEFAULT_ACTOR", "system")
DEFAULT_ORG_KEY = os.getenv("TECHLAW_DEFAULT_ORG", "default-org")

DETECTION_STATE_MAP = {
    "discovered": "new",
    "in_review": "triaged",
    "linked": "confirmed",
    "discarded": "false_positive",
}
MATCH_DECISIONS = {"pending", "accepted", "rejected"}


@dataclass
class RequestContext:
    org_id: uuid.UUID
    actor_id: uuid.UUID
    actor_type: str
    actor_display_name: str


class TechLawError(Exception):
    """Raised when normalization cannot proceed."""


_DB_AVAILABLE: Optional[bool] = None


def is_enabled() -> bool:
    return _db_available()


def build_context(
    actor_id: Optional[str] = None,
    org_id: Optional[str] = None,
    actor_type: str = "system",
    actor_display_name: Optional[str] = None,
) -> Optional[RequestContext]:
    if not is_enabled():
        return None
    org_value = org_id or DEFAULT_ORG_KEY
    actor_value = actor_id or DEFAULT_ACTOR_KEY
    context = RequestContext(
        org_id=_coerce_uuid(org_value, ORG_NAMESPACE),
        actor_id=_coerce_uuid(actor_value, ACTOR_NAMESPACE),
        actor_type=actor_type,
        actor_display_name=actor_display_name or actor_value,
    )
    _ensure_org(context.org_id, str(org_value))
    _ensure_actor(context)
    return context


def get_detection_event(ctx: RequestContext, detection_id: str) -> Optional[Dict[str, Any]]:
    if not is_enabled():
        return None
    normalized = _parse_uuid(detection_id)
    if not normalized:
        raise TechLawError("detection_event id is invalid")
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT *
                FROM detection_event
                WHERE id = %s
                  AND org_id = %s
                LIMIT 1
                """,
                (normalized, str(ctx.org_id)),
            )
            row = cur.fetchone()
            return dict(row) if row else None


def list_case_events(
    ctx: RequestContext,
    entity_type: str,
    entity_id: str,
) -> List[Dict[str, Any]]:
    if not is_enabled():
        return []
    with _connect() as conn:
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
                (str(ctx.org_id), entity_type, entity_id),
            )
            return [dict(row) for row in cur.fetchall()]


def create_detection_event(
    ctx: RequestContext,
    source_type: str,
    source_locator: str,
    matter_id: Optional[str] = None,
    notes: Optional[str] = None,
    detected_at: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not ctx or not is_enabled():
        return None
    inserted_at = _normalize_timestamp(detected_at)
    matter_uuid = _parse_uuid(matter_id)
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO detection_event (
                  org_id, matter_id, source_type, source_locator, detected_at,
                  state, created_at, created_by_actor_id, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    str(ctx.org_id),
                    matter_uuid,
                    source_type,
                    source_locator,
                    inserted_at,
                    "new",
                    inserted_at,
                    str(ctx.actor_id),
                    notes,
                ),
            )
            row = cur.fetchone()
    if not row:
        return None
    detection = dict(row)
    _emit_case_event(
        ctx,
        detection.get("matter_id"),
        "detection_event",
        detection["id"],
        "detection.created",
        {
            "state": detection.get("state"),
            "source_type": detection.get("source_type"),
            "source_locator": detection.get("source_locator"),
        },
    )
    return detection


def add_detection_artifact(
    ctx: RequestContext,
    detection_event_id: str,
    artifact_type: str,
    uri: str,
    hash: Optional[str] = None,
    captured_at: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    if not ctx or not is_enabled():
        return None
    detection = get_detection_event(ctx, detection_event_id)
    if not detection:
        raise TechLawError("detection_event not found")
    captured = _normalize_timestamp(captured_at)
    metadata_payload = metadata or {}
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO detection_artifact (
                  org_id, detection_event_id, artifact_type, uri, hash,
                  captured_at, metadata, created_at, created_by_actor_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                RETURNING *
                """,
                (
                    str(ctx.org_id),
                    str(detection["id"]),
                    artifact_type,
                    uri,
                    hash,
                    captured,
                    json.dumps(metadata_payload),
                    captured,
                    str(ctx.actor_id),
                ),
            )
            artifact = cur.fetchone()
    _emit_case_event(
        ctx,
        detection.get("matter_id"),
        "detection_event",
        detection["id"],
        "detection.artifact_added",
        {
            "artifact_type": artifact.get("artifact_type"),
            "uri": artifact.get("uri"),
        },
    )
    return dict(artifact)


def change_detection_state(
    ctx: RequestContext,
    detection_event_id: str,
    new_state: str,
    reason: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not ctx or not is_enabled():
        return None
    detection = get_detection_event(ctx, detection_event_id)
    if not detection:
        raise TechLawError("detection_event not found")
    old_state = detection.get("state")
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE detection_event
                SET state = %s
                WHERE id = %s
                  AND org_id = %s
                RETURNING *
                """,
                (new_state, str(detection["id"]), str(ctx.org_id)),
            )
            updated = cur.fetchone()
    if not updated:
        return None
    _emit_case_event(
        ctx,
        updated.get("matter_id"),
        "detection_event",
        updated["id"],
        "detection.state_changed",
        {"from": old_state, "to": updated.get("state"), "reason": reason},
    )
    return dict(updated)


def create_match(
    ctx: RequestContext,
    detection_event_id: str,
    work_id: str,
    pair_id: str,
    confidence: float,
    method: str,
    rationale: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not ctx or not is_enabled():
        return None
    detection = get_detection_event(ctx, detection_event_id)
    if not detection:
        raise TechLawError("detection_event not found")
    work_uuid = _parse_uuid(work_id)
    if not work_uuid:
        raise TechLawError("work_id must be a UUID string")

    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO match (
                  org_id, detection_event_id, work_id, pair_id, confidence,
                  method, rationale, created_at, created_by_actor_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    str(ctx.org_id),
                    str(detection["id"]),
                    str(work_uuid),
                    pair_id,
                    Decimal(str(confidence)),
                    method,
                    rationale,
                    datetime.now(timezone.utc),
                    str(ctx.actor_id),
                ),
            )
            row = cur.fetchone()
    if not row:
        return None
    _emit_case_event(
        ctx,
        detection.get("matter_id"),
        "match",
        row["id"],
        "match.created",
        {
            "confidence": float(row.get("confidence", 0)),
            "method": row.get("method"),
            "pair_id": row.get("pair_id"),
            "work_id": row.get("work_id"),
        },
    )
    return dict(row)


def record_match_decision(
    ctx: RequestContext,
    pair_id: str,
    decision_state: str,
    rationale: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not ctx or not is_enabled():
        return None
    if decision_state not in MATCH_DECISIONS:
        raise TechLawError("invalid match decision state")
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE match
                SET decision_state = %s,
                    rationale = %s,
                    decided_by_actor_id = %s,
                    decided_at = %s
                WHERE org_id = %s
                  AND pair_id = %s
                RETURNING *
                """,
                (
                    decision_state,
                    rationale,
                    str(ctx.actor_id),
                    datetime.now(timezone.utc),
                    str(ctx.org_id),
                    pair_id,
                ),
            )
            row = cur.fetchone()
    if not row:
        raise TechLawError("match not found")
    detection = get_detection_event(ctx, row["detection_event_id"])
    matter_id = detection.get("matter_id") if detection else None
    _emit_case_event(
        ctx,
        matter_id,
        "match",
        row["id"],
        "match.decision_recorded",
        {"decision_state": decision_state, "rationale": rationale},
    )
    return dict(row)


# Internal helpers

def _db_dsn() -> str:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError(
            "DATABASE_URL is required. Set it to a reachable Postgres DSN, e.g. "
            "postgresql://postgres@127.0.0.1:5432/iptakedown_test?sslmode=disable"
        )
    return dsn


def _connect():
    if psycopg2 is None:
        raise TechLawError("psycopg2 is required for TechLaw normalization")
    return psycopg2.connect(_db_dsn())


def _db_available() -> bool:
    global _DB_AVAILABLE
    if _DB_AVAILABLE is not None:
        return _DB_AVAILABLE
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for TechLaw normalization")
    dsn = _db_dsn()
    try:
        conn = psycopg2.connect(dsn, connect_timeout=3)
        conn.close()
        _DB_AVAILABLE = True
    except Exception:
        _DB_AVAILABLE = False
    return _DB_AVAILABLE


def _emit_case_event(
    ctx: RequestContext,
    matter_id: Optional[Any],
    entity_type: str,
    entity_id: str,
    event_type: str,
    payload: Dict[str, Any],
) -> None:
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO case_event (
                  id, org_id, matter_id, entity_type, entity_id,
                  event_type, payload_json, actor_id
                )
                VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s::jsonb, %s)
                """,
                (
                    str(ctx.org_id),
                    _parse_uuid(matter_id),
                    entity_type,
                    entity_id,
                    event_type,
                    json.dumps(payload, default=str),
                    str(ctx.actor_id),
                ),
            )
    audit_events.record_crud(
        entity_type="case_event",
        entity_id=str(entity_id),
        action="create",
        before={},
        after={"event_type": event_type, "payload": payload},
        actor_id=str(ctx.actor_id),
        org_id=str(ctx.org_id),
        meta={"entity_type": entity_type, "matter_id": str(matter_id or "")},
    )


def _coerce_uuid(value: str, namespace: uuid.UUID) -> uuid.UUID:
    candidate = str(value or "").strip()
    if not candidate:
        return uuid.uuid5(namespace, "default")
    try:
        return uuid.UUID(candidate)
    except ValueError:
        return uuid.uuid5(namespace, candidate)


def _parse_uuid(value: Optional[Any]) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return None


def _normalize_timestamp(value: Optional[str]) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    candidate = str(value)
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    parsed = datetime.fromisoformat(candidate)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _ensure_org(org_id: uuid.UUID, name: str) -> None:
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orgs (id, name)
                VALUES (%s, %s)
                ON CONFLICT (id) DO UPDATE
                  SET name = EXCLUDED.name
                """,
                (str(org_id), name),
            )


def _ensure_actor(ctx: RequestContext) -> None:
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO actors (id, org_id, actor_type, display_name)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    str(ctx.actor_id),
                    str(ctx.org_id),
                    ctx.actor_type,
                    ctx.actor_display_name,
                ),
            )
