"""Legal actions and attorney approvals for notice gating."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from typing import Any, Dict, Optional
import uuid

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from engine import audit_events, audit_logger, notice_store


class LegalActionError(RuntimeError):
    def __init__(self, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.status_code = status_code


ACTION_TYPES = {"NOTICE_DRAFT", "NOTICE_SENT"}


@dataclass
class GuardResult:
    allowed: bool
    reason: Optional[str] = None
    draft_action_id: Optional[str] = None
    approval_id: Optional[str] = None
    approval_hash: Optional[str] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def gate_enforced() -> bool:
    return _env_flag("ATTORNEY_GATE_ENFORCED", "false")


def _dsn() -> str:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise LegalActionError("DATABASE_URL must be set for attorney approvals.", 409)
    return dsn


def _connect():
    if psycopg2 is None:
        raise LegalActionError("psycopg2 is required for attorney approvals.", 409)
    return psycopg2.connect(_dsn())


def _maybe_uuid(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def compute_notice_payload_hash(notice: Dict[str, Any]) -> str:
    core = notice_store._extract_core_fields(notice)
    payload = _canonical_json(core)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _lookup_case_for_notice(cur, notice_id: str) -> Optional[Dict[str, str]]:
    cur.execute(
        "SELECT id, org_id FROM cases WHERE external_ref = %s",
        (notice_id,),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {"case_id": str(row[0]), "org_id": str(row[1])}


def _safe_audit(
    actor_id: str, action: str, before: Dict[str, Any], after: Dict[str, Any], meta: Dict[str, Any]
) -> None:
    try:
        audit_logger.append_event(actor_id=actor_id, action=action, before=before, after=after, meta=meta)
    except Exception:
        return


def _warn_would_have_blocked(reason: str, notice_id: str, error: Optional[str] = None) -> None:
    msg = f"ATTORNEY_GATE would_have_blocked: {reason} (notice_id={notice_id})"
    if error:
        msg = f"{msg} error={error}"
    _LOGGER.warning(msg)


def ensure_notice_draft_action(
    notice_id: str,
    notice: Dict[str, Any],
    actor_id: str,
    *,
    base_dir: str = "data",
) -> Optional[Dict[str, Any]]:
    if not notice_id:
        raise LegalActionError("notice_id is required.", 409)
    payload_hash = compute_notice_payload_hash(notice)
    created_by = _maybe_uuid(actor_id)

    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                case_info = _lookup_case_for_notice(cur, notice_id)
                if not case_info:
                    if gate_enforced():
                        raise LegalActionError("case not found for notice_id.", 409)
                    _warn_would_have_blocked("case_not_found", notice_id)
                    _safe_audit(
                        actor_id,
                        "WOULD_HAVE_BLOCKED",
                        before={},
                        after={"notice_id": notice_id},
                        meta={
                            "reason": "case_not_found",
                            "action": "NOTICE_DRAFT",
                            "gate": "attorney",
                            "would_have_blocked": True,
                        },
                    )
                    return None

                cur.execute(
                    """
                    SELECT id, payload_hash
                    FROM legal_actions
                    WHERE action_type = 'NOTICE_DRAFT'
                      AND subject_ref = %s
                      AND payload_hash = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (notice_id, payload_hash),
                )
                row = cur.fetchone()
                if row:
                    return {
                        "id": str(row[0]),
                        "payload_hash": str(row[1]),
                        "case_id": case_info["case_id"],
                        "org_id": case_info["org_id"],
                    }

                cur.execute(
                    """
                    INSERT INTO legal_actions (
                      id, org_id, case_id, action_type, subject_ref, payload_hash, created_by, created_at
                    )
                    VALUES (gen_random_uuid(), %s, %s, 'NOTICE_DRAFT', %s, %s, %s, now())
                    RETURNING id, created_at
                    """,
                    (
                        case_info["org_id"],
                        case_info["case_id"],
                        notice_id,
                        payload_hash,
                        created_by,
                    ),
                )
                inserted = cur.fetchone()
            conn.commit()
    except LegalActionError as exc:
        if gate_enforced():
            raise
        _warn_would_have_blocked("draft_creation_failed", notice_id, str(exc))
        _safe_audit(
            actor_id,
            "WOULD_HAVE_BLOCKED",
            before={},
            after={"notice_id": notice_id},
            meta={
                "reason": "draft_creation_failed",
                "error": str(exc),
                "gate": "attorney",
                "would_have_blocked": True,
            },
        )
        return None
    except Exception as exc:
        if gate_enforced():
            raise LegalActionError(str(exc), 409) from exc
        _warn_would_have_blocked("draft_creation_failed", notice_id, str(exc))
        _safe_audit(
            actor_id,
            "WOULD_HAVE_BLOCKED",
            before={},
            after={"notice_id": notice_id},
            meta={
                "reason": "draft_creation_failed",
                "error": str(exc),
                "gate": "attorney",
                "would_have_blocked": True,
            },
        )
        return None

    action_id = str(inserted[0])
    created_at = inserted[1] if inserted else _now_iso()
    payload = {
        "id": action_id,
        "org_id": case_info["org_id"],
        "case_id": case_info["case_id"],
        "action_type": "NOTICE_DRAFT",
        "subject_ref": notice_id,
        "payload_hash": payload_hash,
        "created_by": created_by,
        "created_at": str(created_at),
    }
    _safe_audit(
        actor_id,
        "LEGAL_ACTION_CREATED",
        before={},
        after=payload,
        meta={"action_type": "NOTICE_DRAFT", "notice_id": notice_id},
    )
    audit_events.record_crud(
        entity_type="legal_action",
        entity_id=action_id,
        action="create",
        before={},
        after=payload,
        actor_id=created_by or actor_id,
        org_id=case_info["org_id"],
        meta={"action_type": "NOTICE_DRAFT", "notice_id": notice_id},
        base_dir=base_dir,
    )
    return payload


def create_attorney_approval(
    legal_action_id: str,
    attorney_id: str,
    approval_hash: str,
    note: Optional[str] = None,
    *,
    base_dir: str = "data",
) -> Dict[str, Any]:
    action_uuid = _maybe_uuid(legal_action_id)
    attorney_uuid = _maybe_uuid(attorney_id)
    if not action_uuid:
        raise LegalActionError("legal_action_id must be a UUID.", 409)
    if not attorney_uuid:
        raise LegalActionError("attorney_id must be a UUID.", 409)
    if not approval_hash:
        raise LegalActionError("approval_hash is required.", 409)

    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT org_id FROM legal_actions WHERE id = %s",
                (action_uuid,),
            )
            row = cur.fetchone()
            if not row:
                raise LegalActionError("legal_action_id not found.", 404)
            org_id = str(row[0])

            cur.execute(
                "SELECT actor_type FROM actors WHERE id = %s",
                (attorney_uuid,),
            )
            row = cur.fetchone()
            if not row:
                raise LegalActionError("attorney_id not found.", 404)
            actor_type = str(row[0])
            if actor_type != "lawyer":
                raise LegalActionError("Attorney approval requires actor_type=lawyer.", 403)

            cur.execute(
                """
                INSERT INTO attorney_approvals (
                  id, legal_action_id, attorney_id, approved_at, approval_hash, note
                )
                VALUES (gen_random_uuid(), %s, %s, now(), %s, %s)
                RETURNING id, approved_at
                """,
                (action_uuid, attorney_uuid, approval_hash, note),
            )
            inserted = cur.fetchone()
        conn.commit()

    approval_id = str(inserted[0])
    approved_at = inserted[1] if inserted else _now_iso()
    payload = {
        "id": approval_id,
        "legal_action_id": action_uuid,
        "attorney_id": attorney_uuid,
        "approved_at": str(approved_at),
        "approval_hash": approval_hash,
        "note": note,
    }
    _safe_audit(
        attorney_id,
        "ATTORNEY_APPROVAL_RECORDED",
        before={},
        after=payload,
        meta={"legal_action_id": action_uuid},
    )
    audit_events.record_crud(
        entity_type="attorney_approval",
        entity_id=approval_id,
        action="create",
        before={},
        after=payload,
        actor_id=attorney_uuid,
        org_id=org_id,
        meta={"legal_action_id": action_uuid},
        base_dir=base_dir,
    )
    return payload


def _find_latest_draft_action(cur, notice_id: str, payload_hash: str) -> Optional[Dict[str, str]]:
    cur.execute(
        """
        SELECT id, org_id, case_id, payload_hash
        FROM legal_actions
        WHERE action_type = 'NOTICE_DRAFT'
          AND subject_ref = %s
          AND payload_hash = %s
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (notice_id, payload_hash),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "org_id": str(row[1]),
        "case_id": str(row[2]) if row[2] else None,
        "payload_hash": str(row[3]),
    }


def _find_approval(cur, legal_action_id: str, approval_hash: str) -> Optional[Dict[str, str]]:
    cur.execute(
        """
        SELECT id, approved_at, approval_hash
        FROM attorney_approvals
        WHERE legal_action_id = %s
          AND approval_hash = %s
        ORDER BY approved_at DESC
        LIMIT 1
        """,
        (legal_action_id, approval_hash),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {"id": str(row[0]), "approved_at": str(row[1]), "approval_hash": str(row[2])}


def require_approval_for_notice_send(
    notice_id: str,
    notice: Dict[str, Any],
    actor_id: str,
    *,
    base_dir: str = "data",
) -> GuardResult:
    payload_hash = compute_notice_payload_hash(notice)
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                draft = _find_latest_draft_action(cur, notice_id, payload_hash)
                if not draft:
                    draft = ensure_notice_draft_action(notice_id, notice, actor_id, base_dir=base_dir)
                if not draft:
                    if gate_enforced():
                        raise LegalActionError("NOTICE_DRAFT missing.", 409)
                    _warn_would_have_blocked("draft_missing", notice_id)
                    _safe_audit(
                        actor_id,
                        "WOULD_HAVE_BLOCKED",
                        before={},
                        after={"notice_id": notice_id},
                        meta={
                            "reason": "draft_missing",
                            "payload_hash": payload_hash,
                            "gate": "attorney",
                            "would_have_blocked": True,
                        },
                    )
                    return GuardResult(allowed=True, reason="draft_missing")
                draft_id = draft["id"]
                approval = _find_approval(cur, draft_id, payload_hash)
                if not approval:
                    if gate_enforced():
                        raise LegalActionError("Attorney approval required.", 409)
                    _warn_would_have_blocked("approval_missing", notice_id)
                    _safe_audit(
                        actor_id,
                        "WOULD_HAVE_BLOCKED",
                        before={},
                        after={"notice_id": notice_id},
                        meta={
                            "reason": "approval_missing",
                            "draft_action_id": draft_id,
                            "gate": "attorney",
                            "would_have_blocked": True,
                        },
                    )
                    return GuardResult(allowed=True, reason="approval_missing", draft_action_id=draft_id)
                return GuardResult(
                    allowed=True,
                    draft_action_id=draft_id,
                    approval_id=approval["id"],
                    approval_hash=approval["approval_hash"],
                )
    except LegalActionError as exc:
        if gate_enforced():
            raise
        _warn_would_have_blocked("approval_check_failed", notice_id, str(exc))
        _safe_audit(
            actor_id,
            "WOULD_HAVE_BLOCKED",
            before={},
            after={"notice_id": notice_id},
            meta={
                "reason": "approval_check_failed",
                "error": str(exc),
                "gate": "attorney",
                "would_have_blocked": True,
            },
        )
        return GuardResult(allowed=True, reason="approval_check_failed")
    except Exception as exc:
        if gate_enforced():
            raise LegalActionError(str(exc), 409) from exc
        _warn_would_have_blocked("approval_check_failed", notice_id, str(exc))
        _safe_audit(
            actor_id,
            "WOULD_HAVE_BLOCKED",
            before={},
            after={"notice_id": notice_id},
            meta={
                "reason": "approval_check_failed",
                "error": str(exc),
                "gate": "attorney",
                "would_have_blocked": True,
            },
        )
        return GuardResult(allowed=True, reason="approval_check_failed")


def record_notice_sent_action(
    notice_id: str,
    notice: Dict[str, Any],
    actor_id: str,
    *,
    base_dir: str = "data",
) -> Optional[Dict[str, Any]]:
    payload_hash = compute_notice_payload_hash(notice)
    created_by = _maybe_uuid(actor_id)
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                case_info = _lookup_case_for_notice(cur, notice_id)
                if not case_info:
                    if gate_enforced():
                        raise LegalActionError("case not found for notice_id.", 409)
                    _warn_would_have_blocked("case_not_found", notice_id)
                    _safe_audit(
                        actor_id,
                        "WOULD_HAVE_BLOCKED",
                        before={},
                        after={"notice_id": notice_id},
                        meta={
                            "reason": "case_not_found",
                            "action": "NOTICE_SENT",
                            "gate": "attorney",
                            "would_have_blocked": True,
                        },
                    )
                    return None
                cur.execute(
                    """
                    INSERT INTO legal_actions (
                      id, org_id, case_id, action_type, subject_ref, payload_hash, created_by, created_at
                    )
                    VALUES (gen_random_uuid(), %s, %s, 'NOTICE_SENT', %s, %s, %s, now())
                    RETURNING id, created_at
                    """,
                    (
                        case_info["org_id"],
                        case_info["case_id"],
                        notice_id,
                        payload_hash,
                        created_by,
                    ),
                )
                inserted = cur.fetchone()
            conn.commit()
    except LegalActionError as exc:
        if gate_enforced():
            raise
        _warn_would_have_blocked("notice_sent_record_failed", notice_id, str(exc))
        _safe_audit(
            actor_id,
            "WOULD_HAVE_BLOCKED",
            before={},
            after={"notice_id": notice_id},
            meta={
                "reason": "notice_sent_record_failed",
                "error": str(exc),
                "gate": "attorney",
                "would_have_blocked": True,
            },
        )
        return None
    except Exception as exc:
        if gate_enforced():
            raise LegalActionError(str(exc), 409) from exc
        _warn_would_have_blocked("notice_sent_record_failed", notice_id, str(exc))
        _safe_audit(
            actor_id,
            "WOULD_HAVE_BLOCKED",
            before={},
            after={"notice_id": notice_id},
            meta={
                "reason": "notice_sent_record_failed",
                "error": str(exc),
                "gate": "attorney",
                "would_have_blocked": True,
            },
        )
        return None

    action_id = str(inserted[0])
    created_at = inserted[1] if inserted else _now_iso()
    payload = {
        "id": action_id,
        "org_id": case_info["org_id"],
        "case_id": case_info["case_id"],
        "action_type": "NOTICE_SENT",
        "subject_ref": notice_id,
        "payload_hash": payload_hash,
        "created_by": created_by,
        "created_at": str(created_at),
    }
    _safe_audit(
        actor_id,
        "LEGAL_ACTION_CREATED",
        before={},
        after=payload,
        meta={"action_type": "NOTICE_SENT", "notice_id": notice_id},
    )
    audit_events.record_crud(
        entity_type="legal_action",
        entity_id=action_id,
        action="create",
        before={},
        after=payload,
        actor_id=created_by or actor_id,
        org_id=case_info["org_id"],
        meta={"action_type": "NOTICE_SENT", "notice_id": notice_id},
        base_dir=base_dir,
    )
    return payload
_LOGGER = logging.getLogger(__name__)
