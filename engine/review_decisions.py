"""Review decision records (no gating logic yet)."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any, Dict, List, Optional
import uuid

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from engine import audit_events, audit_logger


class ReviewDecisionError(RuntimeError):
    """Raised when review decision storage fails."""


REVIEW_TYPES = {"STANDING", "FAIR_USE", "GOOD_FAITH", "COUNTER_REVIEW"}
DECISIONS = {"APPROVE", "REJECT", "NEEDS_INFO"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def _gates_enabled() -> bool:
    return _env_flag("REVIEW_GATES_ENABLED", "false")


def _standing_allowed_roles() -> set[str]:
    raw = os.getenv("REVIEW_STANDING_ALLOWED_ROLES", "lawyer,staff")
    roles = {item.strip().lower() for item in raw.split(",") if item.strip()}
    if "analyst" in roles:
        roles.add("staff")
    return roles or {"lawyer"}


def _dsn() -> str:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise ReviewDecisionError("DATABASE_URL must be set for review decisions.")
    return dsn


def _connect():
    if psycopg2 is None:
        raise ReviewDecisionError("psycopg2 is required for review decisions.")
    return psycopg2.connect(_dsn())


def _parse_uuid(value: str, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ReviewDecisionError(f"{field_name} must be a UUID.") from exc


def _safe_audit(
    actor_id: str, action: str, before: Dict[str, Any], after: Dict[str, Any], meta: Dict[str, Any]
) -> None:
    try:
        audit_logger.append_event(
            actor_id=actor_id, action=action, before=before, after=after, meta=meta
        )
    except Exception:
        return


def _load_actor_role(cur, reviewer_id: str) -> Optional[Dict[str, Any]]:
    cur.execute("SELECT id, org_id, actor_type FROM actors WHERE id = %s", (reviewer_id,))
    row = cur.fetchone()
    if not row:
        return None
    return {"id": str(row[0]), "org_id": str(row[1]), "actor_type": str(row[2])}


def _load_case_org(cur, case_id: str) -> Optional[str]:
    cur.execute("SELECT org_id FROM cases WHERE id = %s", (case_id,))
    row = cur.fetchone()
    if not row:
        return None
    return str(row[0])


def _authorize(review_type: str, actor_type: str) -> None:
    if not _gates_enabled():
        return
    normalized = actor_type.lower()
    if review_type == "STANDING":
        if normalized not in _standing_allowed_roles():
            raise ReviewDecisionError("STANDING reviews require authorized roles.")
        return
    if normalized != "lawyer":
        raise ReviewDecisionError(f"{review_type} reviews require attorney approval.")


def create_review_decision(
    case_id: str,
    review_type: str,
    decision: str,
    rationale: Optional[str],
    reviewer_id: str,
    *,
    base_dir: str = "data",
) -> Dict[str, Any]:
    review_type = str(review_type or "").upper().strip()
    decision = str(decision or "").upper().strip()
    if review_type not in REVIEW_TYPES:
        raise ReviewDecisionError("review_type is invalid.")
    if decision not in DECISIONS:
        raise ReviewDecisionError("decision is invalid.")

    case_uuid = _parse_uuid(case_id, "case_id")
    reviewer_uuid = _parse_uuid(reviewer_id, "reviewer_id")

    with _connect() as conn:
        with conn.cursor() as cur:
            org_id = _load_case_org(cur, str(case_uuid))
            if not org_id:
                raise ReviewDecisionError("case_id not found.")
            actor = _load_actor_role(cur, str(reviewer_uuid))
            if not actor:
                raise ReviewDecisionError("reviewer_id not found.")
            if actor["org_id"] != org_id:
                raise ReviewDecisionError("reviewer_id org mismatch.")
            _authorize(review_type, actor["actor_type"])

            cur.execute(
                """
                INSERT INTO review_decisions (
                  id, org_id, case_id, review_type, decision, rationale, reviewer_id, created_at
                )
                VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, now())
                RETURNING id, created_at
                """,
                (
                    org_id,
                    str(case_uuid),
                    review_type,
                    decision,
                    rationale,
                    str(reviewer_uuid),
                ),
            )
            inserted = cur.fetchone()
            if not inserted:
                raise ReviewDecisionError("Failed to insert review decision.")
            decision_id, created_at = inserted
        conn.commit()

    payload = {
        "id": str(decision_id),
        "org_id": org_id,
        "case_id": str(case_uuid),
        "review_type": review_type,
        "decision": decision,
        "rationale": rationale,
        "reviewer_id": str(reviewer_uuid),
        "created_at": str(created_at) if created_at else _now_iso(),
    }
    _safe_audit(
        reviewer_id,
        "REVIEW_DECISION_RECORDED",
        before={},
        after=payload,
        meta={"review_type": review_type, "decision": decision, "case_id": str(case_uuid)},
    )
    audit_events.record_crud(
        entity_type="review_decision",
        entity_id=str(decision_id),
        action="create",
        before={},
        after=payload,
        actor_id=str(reviewer_uuid),
        org_id=org_id,
        meta={"review_type": review_type, "decision": decision, "case_id": str(case_uuid)},
        base_dir=base_dir,
    )
    return payload


def list_review_decisions(case_id: str) -> List[Dict[str, Any]]:
    case_uuid = _parse_uuid(case_id, "case_id")
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, org_id, case_id, review_type, decision, rationale, reviewer_id, created_at
                FROM review_decisions
                WHERE case_id = %s
                ORDER BY created_at DESC
                """,
                (str(case_uuid),),
            )
            rows = cur.fetchall()
    results: List[Dict[str, Any]] = []
    for row in rows:
        results.append(
            {
                "id": str(row[0]),
                "org_id": str(row[1]),
                "case_id": str(row[2]),
                "review_type": str(row[3]),
                "decision": str(row[4]),
                "rationale": row[5],
                "reviewer_id": str(row[6]),
                "created_at": str(row[7]),
            }
        )
    return results
