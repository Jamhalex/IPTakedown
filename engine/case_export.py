"""Case export packet builder for court survivability."""

from __future__ import annotations

from datetime import date, datetime, timezone
import uuid
from decimal import Decimal
import io
import json
import os
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
import zipfile

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]
    RealDictCursor = None  # type: ignore[assignment]


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def export_enabled() -> bool:
    return _env_flag("EXPORT_ENABLED", "false")


def _dsn() -> str:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL must be set to a reachable Postgres DSN.")
    return dsn


def _connect():
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for case export.")
    return psycopg2.connect(_dsn())


def _parse_iso8601(value: str) -> Optional[datetime]:
    if not value:
        return None
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _normalize_value(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_normalize_value(item) for item in value]
    return value


def _fetch_one(sql: str, params: Sequence[Any]) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row else None


def _fetch_all(sql: str, params: Sequence[Any]) -> List[Dict[str, Any]]:
    with _connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]


def _sanitize_actor(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "actor_id": str(row.get("id") or row.get("actor_id") or ""),
        "display_name": row.get("display_name"),
        "actor_type": row.get("actor_type"),
    }


def _dedupe_rows(rows: Iterable[Dict[str, Any]], key: str) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    output: List[Dict[str, Any]] = []
    for row in rows:
        value = str(row.get(key) or "")
        if not value or value in seen:
            continue
        seen.add(value)
        output.append(row)
    return output


def _canonical_json(payload: Dict[str, Any]) -> str:
    normalized = _normalize_value(payload)
    return json.dumps(normalized, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _zip_packet(packet_json: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        info = zipfile.ZipInfo("packet.json")
        info.date_time = (1980, 1, 1, 0, 0, 0)
        archive.writestr(info, packet_json)
    return buffer.getvalue()


def export_case_packet(
    *,
    case_id: str,
    org_id: str,
    include_zip: bool = False,
) -> Dict[str, Any]:
    if not export_enabled():
        raise RuntimeError("EXPORT_ENABLED is false.")
    if not case_id:
        raise ValueError("case_id is required.")
    if not org_id:
        raise ValueError("org_id is required.")

    case_row = _fetch_one(
        """
        SELECT c.id AS case_id,
               c.org_id,
               c.matter_id,
               c.notice_id,
               c.title,
               c.status,
               c.external_ref,
               c.created_at,
               m.title AS matter_title,
               m.status AS matter_status,
               m.client_id,
               cl.name AS client_name,
               cl.status AS client_status
        FROM cases c
        LEFT JOIN matters m ON m.id = c.matter_id AND m.org_id = c.org_id
        LEFT JOIN clients cl ON cl.id = m.client_id AND cl.org_id = c.org_id
        WHERE c.id = %s AND c.org_id = %s
        LIMIT 1
        """,
        (case_id, org_id),
    )
    if not case_row:
        raise ValueError("case not found.")

    notice_ids_rows = _fetch_all(
        """
        SELECT id AS notice_id
        FROM notices
        WHERE org_id = %s
          AND (id = %s OR matter_id = %s)
        ORDER BY created_at ASC, id ASC
        """,
        (org_id, case_row.get("notice_id"), case_row.get("matter_id")),
    )
    notice_ids = [str(row.get("notice_id") or "") for row in notice_ids_rows if row.get("notice_id")]
    notice_ids = sorted(set(notice_ids))

    notices = _fetch_all(
        """
        SELECT id AS notice_id,
               matter_id,
               provider_id,
               evidence_package_id,
               state,
               created_by,
               created_at,
               approved_by,
               approved_at,
               sent_at,
               actioned_at,
               failure_reason
        FROM notices
        WHERE org_id = %s
          AND id = ANY(%s::uuid[])
        ORDER BY created_at ASC, id ASC
        """,
        (org_id, notice_ids),
    )

    notice_versions = _fetch_all(
        """
        SELECT notice_id,
               version_no,
               body_text,
               body_sha256,
               created_by,
               created_at
        FROM notice_versions
        WHERE org_id = %s
          AND notice_id = ANY(%s::uuid[])
        ORDER BY notice_id ASC, version_no ASC
        """,
        (org_id, notice_ids),
    )

    legal_actions = _fetch_all(
        """
        SELECT id,
               case_id,
               action_type,
               subject_ref,
               payload_hash,
               created_by,
               created_at
        FROM legal_actions
        WHERE org_id = %s
          AND (case_id = %s OR subject_ref = ANY(%s::text[]))
        ORDER BY created_at ASC, id ASC
        """,
        (org_id, case_id, notice_ids),
    )
    legal_action_ids = [str(row.get("id") or "") for row in legal_actions if row.get("id")]
    approvals = []
    if legal_action_ids:
        approvals = _fetch_all(
            """
            SELECT appr.id,
                   appr.legal_action_id,
                   appr.approval_hash,
                   appr.approved_at,
                   appr.note,
                   actor.id AS attorney_id,
                   actor.display_name AS attorney_name,
                   actor.actor_type AS attorney_type
            FROM attorney_approvals appr
            JOIN actors actor ON actor.id = appr.attorney_id
            WHERE appr.legal_action_id = ANY(%s::uuid[])
            ORDER BY appr.approved_at ASC, appr.id ASC
            """,
            (legal_action_ids,),
        )

    review_decisions = _fetch_all(
        """
        SELECT decision.id,
               decision.review_type,
               decision.decision,
               decision.rationale,
               decision.reviewer_id,
               decision.created_at,
               actor.display_name AS reviewer_name,
               actor.actor_type AS reviewer_type
        FROM review_decisions decision
        JOIN actors actor ON actor.id = decision.reviewer_id
        WHERE decision.org_id = %s
          AND decision.case_id = %s
        ORDER BY decision.created_at ASC, decision.id ASC
        """,
        (org_id, case_id),
    )

    works = _fetch_all(
        """
        SELECT cw.work_id,
               w.title,
               w.work_type,
               w.reference_url,
               w.usco_reg_no,
               cw.evidence_id,
               cw.created_at
        FROM case_works cw
        JOIN works w ON w.id = cw.work_id
        WHERE cw.org_id = %s
          AND cw.case_id = %s
        ORDER BY w.title ASC, cw.work_id ASC
        """,
        (org_id, case_id),
    )

    targets = _fetch_all(
        """
        SELECT t.id AS target_id,
               t.target_type,
               t.locator
        FROM case_targets ct
        JOIN infringement_targets t ON t.id = ct.target_id
        WHERE ct.org_id = %s
          AND ct.case_id = %s
        ORDER BY t.target_type ASC, t.locator ASC
        """,
        (org_id, case_id),
    )

    evidence_ids: List[str] = []
    for row in works:
        evidence_id = row.get("evidence_id")
        if evidence_id:
            evidence_ids.append(str(evidence_id))

    package_ids = [
        str(row.get("evidence_package_id") or "")
        for row in notices
        if row.get("evidence_package_id")
    ]
    package_ids = sorted(set([pid for pid in package_ids if pid]))
    if package_ids:
        package_items = _fetch_all(
            """
            SELECT package_id, evidence_id, created_at
            FROM evidence_package_items
            WHERE package_id = ANY(%s::uuid[])
            ORDER BY package_id ASC, evidence_id ASC
            """,
            (package_ids,),
        )
        for item in package_items:
            evidence_id = item.get("evidence_id")
            if evidence_id:
                evidence_ids.append(str(evidence_id))
    else:
        package_items = []

    evidence_ids = sorted(set([evid for evid in evidence_ids if evid]))
    evidence_objects: List[Dict[str, Any]] = []
    if evidence_ids:
        evidence_objects = _fetch_all(
            """
            SELECT id AS evidence_id,
                   capture_type,
                   sha256,
                   size_bytes,
                   mime_type,
                   captured_at,
                   state,
                   locked_at,
                   verified_at
            FROM evidence_objects
            WHERE org_id = %s
              AND id = ANY(%s::uuid[])
            ORDER BY captured_at ASC, id ASC
            """,
            (org_id, evidence_ids),
        )

    counter_notices = _fetch_all(
        """
        SELECT id AS counter_notice_id,
               notice_id,
               received_at,
               received_via,
               body_text,
               restoration_deadline,
               status,
               handled_by,
               handled_at
        FROM counter_notices
        WHERE org_id = %s
          AND notice_id = ANY(%s::uuid[])
        ORDER BY received_at ASC, id ASC
        """,
        (org_id, notice_ids),
    )
    counter_ids = [str(row.get("counter_notice_id") or "") for row in counter_notices if row.get("counter_notice_id")]

    deadlines = []
    if counter_ids or notice_ids:
        deadlines = _fetch_all(
            """
            SELECT id AS deadline_id,
                   counter_notice_id,
                   notice_id,
                   deadline_type,
                   due_at,
                   status,
                   warned_at,
                   missed_at,
                   created_at,
                   updated_at,
                   metadata
            FROM deadlines
            WHERE org_id = %s
              AND (
                counter_notice_id = ANY(%s::uuid[])
                OR notice_id = ANY(%s::uuid[])
              )
            ORDER BY due_at ASC, id ASC
            """,
            (org_id, counter_ids or [], notice_ids or []),
        )

    case_events = _fetch_all(
        """
        SELECT id,
               matter_id,
               entity_type,
               entity_id,
               event_type,
               actor_id,
               created_at
        FROM case_event
        WHERE org_id = %s
          AND (
            matter_id = %s
            OR entity_id = %s
            OR entity_id = ANY(%s::uuid[])
          )
        ORDER BY created_at ASC, id ASC
        """,
        (org_id, case_row.get("matter_id"), case_id, notice_ids),
    )

    audit_events = _fetch_all(
        """
        SELECT id,
               entity_type,
               entity_id,
               action,
               actor_id,
               occurred_at
        FROM audit_events
        WHERE org_id = %s
          AND (
            entity_id = %s
            OR entity_id = ANY(%s::uuid[])
            OR entity_id = ANY(%s::uuid[])
          )
        ORDER BY occurred_at ASC, id ASC
        """,
        (org_id, case_id, notice_ids, counter_ids or []),
    )

    timeline: List[Dict[str, Any]] = []
    for event in case_events:
        timeline.append(
            {
                "timestamp": event.get("created_at"),
                "source": "case_event",
                "event_type": event.get("event_type"),
                "entity_type": event.get("entity_type"),
                "entity_id": event.get("entity_id"),
                "actor_id": event.get("actor_id"),
            }
        )
    for event in audit_events:
        timeline.append(
            {
                "timestamp": event.get("occurred_at"),
                "source": "audit_events",
                "event_type": event.get("action"),
                "entity_type": event.get("entity_type"),
                "entity_id": event.get("entity_id"),
                "actor_id": event.get("actor_id"),
            }
        )
    timeline.sort(
        key=lambda item: (
            _parse_iso8601(str(item.get("timestamp") or "")) or datetime.max,
            item.get("source") or "",
            item.get("event_type") or "",
            str(item.get("entity_id") or ""),
        )
    )

    packet = {
        "case": {
            "case_id": case_row.get("case_id"),
            "status": case_row.get("status"),
            "title": case_row.get("title"),
            "external_ref": case_row.get("external_ref"),
            "matter_id": case_row.get("matter_id"),
            "notice_id": case_row.get("notice_id"),
            "created_at": case_row.get("created_at"),
        },
        "claimant": {
            "client_id": case_row.get("client_id"),
            "name": case_row.get("client_name"),
            "status": case_row.get("client_status"),
        },
        "matter": {
            "matter_id": case_row.get("matter_id"),
            "title": case_row.get("matter_title"),
            "status": case_row.get("matter_status"),
        },
        "works": works,
        "targets": targets,
        "evidence": {
            "objects": evidence_objects,
            "package_items": package_items,
        },
        "notices": {
            "records": notices,
            "versions": notice_versions,
            "legal_actions": legal_actions,
            "approvals": approvals,
        },
        "review_decisions": review_decisions,
        "counters": {
            "records": counter_notices,
            "deadlines": deadlines,
        },
        "audit_timeline": timeline,
    }

    # Remove obvious PII fields from actor payloads when present.
    for approval in packet["notices"]["approvals"]:
        approval["attorney"] = _sanitize_actor(
            {
                "id": approval.get("attorney_id"),
                "display_name": approval.get("attorney_name"),
                "actor_type": approval.get("attorney_type"),
            }
        )
        approval.pop("attorney_name", None)
        approval.pop("attorney_type", None)
        approval.pop("attorney_id", None)

    for decision in packet["review_decisions"]:
        decision["reviewer"] = _sanitize_actor(
            {
                "id": decision.get("reviewer_id"),
                "display_name": decision.get("reviewer_name"),
                "actor_type": decision.get("reviewer_type"),
            }
        )
        decision.pop("reviewer_name", None)
        decision.pop("reviewer_type", None)

    packet = _normalize_value(packet)

    response: Dict[str, Any] = {"packet": packet}
    if include_zip:
        response["zip_bytes"] = _zip_packet(_canonical_json(packet))
    return response
