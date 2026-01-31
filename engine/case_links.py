"""Case linking helpers (work/evidence and target relationships)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from engine import audit_events, audit_logger


class CaseLinkError(RuntimeError):
    """Raised when linking fails."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dsn() -> str:
    import os

    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise CaseLinkError("DATABASE_URL must be set for case linking.")
    return dsn


def _connect():
    if psycopg2 is None:
        raise CaseLinkError("psycopg2 is required for case linking.")
    return psycopg2.connect(_dsn())


def _parse_uuid(value: str, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise CaseLinkError(f"{field_name} must be a UUID.") from exc


def _maybe_uuid(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _safe_audit(
    actor_id: str, action: str, before: Dict[str, Any], after: Dict[str, Any], meta: Dict[str, Any]
) -> None:
    try:
        audit_logger.append_event(
            actor_id=actor_id, action=action, before=before, after=after, meta=meta
        )
    except Exception:
        # best-effort: never block linking on audit log failures
        return


def linkEvidenceToWork(
    case_id: str,
    evidence_id: str,
    work_id: str,
    *,
    actor_id: str = "system",
) -> Dict[str, Any]:
    case_uuid = _parse_uuid(case_id, "case_id")
    work_uuid = _parse_uuid(work_id, "work_id")
    evidence_uuid = _parse_uuid(evidence_id, "evidence_id")

    actor_uuid = _maybe_uuid(actor_id)
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT org_id FROM cases WHERE id = %s", (str(case_uuid),))
            row = cur.fetchone()
            if not row:
                raise CaseLinkError("case_id not found.")
            org_id = str(row[0])

            cur.execute(
                """
                INSERT INTO case_works (
                  id, org_id, case_id, work_id, evidence_id, created_by, created_at
                )
                VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, now())
                ON CONFLICT (case_id, work_id, evidence_id) DO NOTHING
                RETURNING id, created_at
                """,
                (
                    org_id,
                    str(case_uuid),
                    str(work_uuid),
                    str(evidence_uuid),
                    actor_uuid,
                ),
            )
            inserted = cur.fetchone()
            if inserted:
                link_id, created_at = inserted
            else:
                cur.execute(
                    """
                    SELECT id, created_at
                    FROM case_works
                    WHERE case_id = %s AND work_id = %s AND evidence_id = %s
                    """,
                    (str(case_uuid), str(work_uuid), str(evidence_uuid)),
                )
                existing = cur.fetchone()
                if not existing:
                    raise CaseLinkError("case_works link not found after insert.")
                link_id, created_at = existing

    payload = {
        "id": str(link_id),
        "org_id": org_id,
        "case_id": str(case_uuid),
        "work_id": str(work_uuid),
        "evidence_id": str(evidence_uuid),
        "created_at": str(created_at) if created_at else _now_iso(),
    }
    _safe_audit(
        actor_id,
        "CASE_WORK_LINKED",
        before={},
        after=payload,
        meta={"case_id": str(case_uuid), "work_id": str(work_uuid), "evidence_id": str(evidence_uuid)},
    )
    audit_events.record_crud(
        entity_type="case_work",
        entity_id=str(link_id),
        action="create",
        before={},
        after=payload,
        actor_id=actor_id,
        org_id=org_id,
        meta={"case_id": str(case_uuid), "work_id": str(work_uuid)},
    )
    return payload


def linkTargetToCase(
    case_id: str,
    target_id: str,
    *,
    actor_id: str = "system",
) -> Dict[str, Any]:
    case_uuid = _parse_uuid(case_id, "case_id")
    target_uuid = _parse_uuid(target_id, "target_id")

    actor_uuid = _maybe_uuid(actor_id)
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT org_id FROM cases WHERE id = %s", (str(case_uuid),))
            row = cur.fetchone()
            if not row:
                raise CaseLinkError("case_id not found.")
            org_id = str(row[0])

            cur.execute(
                """
                INSERT INTO case_targets (
                  id, org_id, case_id, target_id, created_by, created_at
                )
                VALUES (gen_random_uuid(), %s, %s, %s, %s, now())
                ON CONFLICT (case_id, target_id) DO NOTHING
                RETURNING id, created_at
                """,
                (
                    org_id,
                    str(case_uuid),
                    str(target_uuid),
                    actor_uuid,
                ),
            )
            inserted = cur.fetchone()
            if inserted:
                link_id, created_at = inserted
            else:
                cur.execute(
                    """
                    SELECT id, created_at
                    FROM case_targets
                    WHERE case_id = %s AND target_id = %s
                    """,
                    (str(case_uuid), str(target_uuid)),
                )
                existing = cur.fetchone()
                if not existing:
                    raise CaseLinkError("case_targets link not found after insert.")
                link_id, created_at = existing

    payload = {
        "id": str(link_id),
        "org_id": org_id,
        "case_id": str(case_uuid),
        "target_id": str(target_uuid),
        "created_at": str(created_at) if created_at else _now_iso(),
    }
    _safe_audit(
        actor_id,
        "CASE_TARGET_LINKED",
        before={},
        after=payload,
        meta={"case_id": str(case_uuid), "target_id": str(target_uuid)},
    )
    audit_events.record_crud(
        entity_type="case_target",
        entity_id=str(link_id),
        action="create",
        before={},
        after=payload,
        actor_id=actor_id,
        org_id=org_id,
        meta={"case_id": str(case_uuid), "target_id": str(target_uuid)},
    )
    return payload
