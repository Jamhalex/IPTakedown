"""Counter-notice escalation and decision workflow."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from engine import audit_logger, counter_notice, deadlines, evidence_engine, notice_store
from engine.counter_notice import DMCACounterNotice


@dataclass
class ServiceProvider:
    provider_id: str
    legal_name: str
    submission_methods: List[str]
    domain_patterns: List[str]
    constraints: Dict[str, Any]
    record_version: str
    status: str


@dataclass
class EvidencePackage:
    state: str
    lock_hash: str
    item_hashes: List[str] = field(default_factory=list)


@dataclass
class DMCANotice:
    notice_id: str
    claim_type: str
    copyrighted_works: List[str]
    infringing_locations: List[str]
    evidence_package: EvidencePackage
    provider_routing: Dict[str, Any]
    statements: Dict[str, bool]
    state: str
    matter_id: Optional[str] = None
    signature: Optional[Dict[str, Any]] = None
    official_at: Optional[str] = None
    parent_notice_id: Optional[str] = None
    supersedes_notice_id: Optional[str] = None
    rejection_context: Optional[Dict[str, Any]] = None
    rejection_history: List[Dict[str, Any]] = field(default_factory=list)
    approved_by: Optional[str] = None


@dataclass
class AdapterResult:
    adapter_id: str
    payload: Dict[str, Any]
    status: str
    errors: List[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


COUNTER_NOTICE_STATES = {
    "received",
    "incomplete",
    "complete",
    "forwarded_to_rightsholder",
    "awaiting_attorney_decision",
    "litigation_hold",
    "allow_restoration",
    "request_more_info",
    "closed",
}


# TODO: Add more granular authorization checks for escalations.


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_iso8601(value: str, field_name: str) -> None:
    if not value:
        raise ValueError(f"{field_name} must be provided.")
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be iso8601.") from exc


def _assert_state(counter_notice: DMCACounterNotice, allowed: List[str], action: str) -> None:
    if counter_notice.state not in allowed:
        raise ValueError(f"{action} requires state in {allowed}.")


def _append_notes(existing: Optional[str], entry: str) -> str:
    if not existing:
        return entry
    return f"{existing}\n{entry}"


def forward_to_rightsholder(
    counter_notice_record: DMCACounterNotice,
    forwarded_at: str,
    actor_id: str,
) -> DMCACounterNotice:
    validated = counter_notice.validate_counter_notice(counter_notice_record, actor_id)
    _assert_state(validated, ["received", "complete"], "forward_to_rightsholder")
    _validate_iso8601(forwarded_at, "forwarded_to_rightsholder_at")
    before = asdict(validated)
    forwarded = replace(
        validated,
        state="forwarded_to_rightsholder",
        forwarded_to_rightsholder_at=forwarded_at,
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    policy = deadlines.get_policy_for_provider(forwarded.provider_id)
    window = deadlines.compute_restoration_window(
        forwarded.received_at,
        forwarded.forwarded_to_rightsholder_at,
        policy,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_NOTICE_FORWARDED",
        before=before,
        after=asdict(forwarded),
        meta={
            "forwarded_to_rightsholder_at": forwarded_at,
            "restoration_window": window,
        },
    )
    updated = counter_notice.update_deadlines(forwarded, actor_id, policy, window)
    return updated


def move_to_attorney_decision(counter_notice: DMCACounterNotice, actor_id: str) -> DMCACounterNotice:
    _assert_state(counter_notice, ["forwarded_to_rightsholder"], "move_to_attorney_decision")
    before = asdict(counter_notice)
    updated = replace(
        counter_notice,
        state="awaiting_attorney_decision",
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_NOTICE_AWAITING_DECISION",
        before=before,
        after=asdict(updated),
        meta={},
    )
    return updated


def set_litigation_hold(counter_notice: DMCACounterNotice, actor_id: str) -> DMCACounterNotice:
    _assert_state(counter_notice, ["awaiting_attorney_decision"], "set_litigation_hold")
    original_notice = notice_store.load_notice(counter_notice.original_notice_id)
    evidence = original_notice.get("evidence_package", {})
    if evidence.get("state") != "locked":
        raise ValueError("Lock evidence first.")
    evidence_ids = evidence_engine.extract_evidence_ids(evidence)
    if evidence_ids and not evidence_engine.verify_locked(evidence_ids):
        raise ValueError("Lock evidence in evidence engine first.")
    before = asdict(counter_notice)
    updated = replace(
        counter_notice,
        state="litigation_hold",
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="LITIGATION_HOLD_SET",
        before=before,
        after=asdict(updated),
        meta={},
    )
    return updated


def allow_restoration(counter_notice: DMCACounterNotice, actor_id: str) -> DMCACounterNotice:
    _assert_state(counter_notice, ["awaiting_attorney_decision"], "allow_restoration")
    before = asdict(counter_notice)
    updated = replace(
        counter_notice,
        state="allow_restoration",
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="ALLOW_RESTORATION_DECIDED",
        before=before,
        after=asdict(updated),
        meta={},
    )
    return updated


def request_more_info(
    counter_notice: DMCACounterNotice, actor_id: str, summary: str
) -> DMCACounterNotice:
    _assert_state(counter_notice, ["awaiting_attorney_decision"], "request_more_info")
    reason = str(summary or "").strip()
    if not reason:
        raise ValueError("info_request_summary is required.")
    before = asdict(counter_notice)
    updated = replace(
        counter_notice,
        state="request_more_info",
        notes=_append_notes(counter_notice.notes, f"MORE_INFO_REQUEST: {reason}"),
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="MORE_INFO_REQUESTED",
        before=before,
        after=asdict(updated),
        meta={"info_request_summary": reason},
    )
    return updated


def close_counter_notice(
    counter_notice: DMCACounterNotice, actor_id: str, reason: str
) -> DMCACounterNotice:
    closure_reason = str(reason or "").strip()
    if not closure_reason:
        raise ValueError("closure reason is required.")
    before = asdict(counter_notice)
    updated = replace(
        counter_notice,
        state="closed",
        notes=_append_notes(counter_notice.notes, f"CLOSED: {closure_reason}"),
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_NOTICE_CLOSED",
        before=before,
        after=asdict(updated),
        meta={"reason": closure_reason},
    )
    return updated
