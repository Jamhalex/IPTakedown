"""Counter-notice data model and completeness checks."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import uuid
from typing import Any, Dict, List, Optional, Tuple

from engine import audit_logger, counter_deadlines, notice_store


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
class DMCACounterNotice:
    counter_notice_id: str
    original_notice_id: str
    matter_id: str
    provider_id: str
    received_at: str
    source_channel: str = "unknown"
    source_evidence_refs: List[str] = field(default_factory=list)
    alleged_infringer: Dict[str, Any] = field(default_factory=dict)
    signature: Dict[str, Any] = field(default_factory=dict)
    statements: Dict[str, Any] = field(default_factory=dict)
    removed_or_disabled_material_location: List[str] = field(default_factory=list)
    completeness_status: str = "incomplete"
    missing_fields: List[str] = field(default_factory=list)
    notes: Optional[str] = None
    state: str = "incomplete"
    forwarded_to_rightsholder_at: Optional[str] = None
    deadline_policy_applied: Optional[Dict[str, Any]] = None
    restoration_window: Optional[Dict[str, Any]] = None
    validated_at: Optional[str] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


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

SOURCE_CHANNELS = {"email", "web_form", "api", "postal_mail", "fax", "unknown"}
SIGNATURE_TYPES = {"electronic", "physical"}
COMPLETENESS_STATUS = {"complete", "incomplete"}


# TODO: Expand structured schema validation for counter-notice intake.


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


def _extract_provider_id(original_notice: Dict[str, Any]) -> Optional[str]:
    routing = original_notice.get("provider_routing", {})
    return routing.get("provider_id") or routing.get("override", {}).get("selected_provider_id")


def is_complete(counter_notice: Dict[str, Any]) -> Tuple[bool, List[str]]:
    missing: List[str] = []
    if not counter_notice.get("original_notice_id"):
        missing.append("original_notice_id")
    if not counter_notice.get("received_at"):
        missing.append("received_at")

    alleged = counter_notice.get("alleged_infringer") or {}
    if not str(alleged.get("name", "")).strip():
        missing.append("alleged_infringer.name")

    signature = counter_notice.get("signature") or {}
    if not signature.get("signed_by"):
        missing.append("signature.signed_by")
    if not signature.get("signed_at"):
        missing.append("signature.signed_at")

    statements = counter_notice.get("statements") or {}
    if not str(statements.get("good_faith_belief_mistake", "")).strip():
        missing.append("statements.good_faith_belief_mistake")
    if not str(statements.get("consent_to_jurisdiction", "")).strip():
        missing.append("statements.consent_to_jurisdiction")

    locations = counter_notice.get("removed_or_disabled_material_location") or []
    if not isinstance(locations, list) or not locations:
        missing.append("removed_or_disabled_material_location")

    return (len(missing) == 0, missing)


def _apply_completeness(
    counter_notice: DMCACounterNotice,
) -> DMCACounterNotice:
    complete, missing = is_complete(asdict(counter_notice))
    status = "complete" if complete else "incomplete"
    state = "received" if complete else "incomplete"
    return replace(counter_notice, completeness_status=status, missing_fields=missing, state=state)


def counter_notice_from_dict(data: Dict[str, Any]) -> DMCACounterNotice:
    source_channel = data.get("source_channel", "unknown")
    if source_channel not in SOURCE_CHANNELS:
        raise ValueError("source_channel is invalid.")
    state = data.get("state", "incomplete")
    if state not in COUNTER_NOTICE_STATES:
        raise ValueError("state is invalid.")
    completeness_status = data.get("completeness_status", "incomplete")
    if completeness_status not in COMPLETENESS_STATUS:
        raise ValueError("completeness_status is invalid.")
    signature = data.get("signature") or {}
    if signature and signature.get("type") and signature.get("type") not in SIGNATURE_TYPES:
        raise ValueError("signature.type is invalid.")
    return DMCACounterNotice(
        counter_notice_id=data["counter_notice_id"],
        original_notice_id=data["original_notice_id"],
        matter_id=data["matter_id"],
        provider_id=data["provider_id"],
        received_at=data["received_at"],
        source_channel=source_channel,
        source_evidence_refs=list(data.get("source_evidence_refs") or []),
        alleged_infringer=dict(data.get("alleged_infringer") or {}),
        signature=dict(signature),
        statements=dict(data.get("statements") or {}),
        removed_or_disabled_material_location=list(
            data.get("removed_or_disabled_material_location") or []
        ),
        completeness_status=completeness_status,
        missing_fields=list(data.get("missing_fields") or []),
        notes=data.get("notes"),
        state=state,
        forwarded_to_rightsholder_at=data.get("forwarded_to_rightsholder_at"),
        deadline_policy_applied=data.get("deadline_policy_applied"),
        restoration_window=data.get("restoration_window"),
        validated_at=data.get("validated_at"),
        created_at=data.get("created_at"),
        created_by=data.get("created_by"),
        updated_at=data.get("updated_at"),
        updated_by=data.get("updated_by"),
    )


def create_counter_notice(
    original_notice_id: str,
    actor_id: str,
    input_json: Dict[str, Any],
) -> DMCACounterNotice:
    if not original_notice_id:
        raise ValueError("original_notice_id is required.")
    if not actor_id:
        raise ValueError("actor_id is required.")

    original_notice = notice_store.load_notice(original_notice_id)
    matter_id = original_notice.get("matter_id")
    if not matter_id:
        raise ValueError("Original notice missing matter_id.")
    provider_id = _extract_provider_id(original_notice)
    if not provider_id:
        raise ValueError("Original notice missing provider_id in routing.")

    counter_notice_id = input_json.get("counter_notice_id")
    if not counter_notice_id:
        raise ValueError("counter_notice_id is required.")

    received_at = input_json.get("received_at", "")
    if received_at:
        _validate_iso8601(received_at, "received_at")

    signature = input_json.get("signature") or {}
    if signature.get("signed_at"):
        _validate_iso8601(signature.get("signed_at"), "signature.signed_at")

    counter_notice = DMCACounterNotice(
        counter_notice_id=counter_notice_id,
        original_notice_id=original_notice_id,
        matter_id=matter_id,
        provider_id=provider_id,
        received_at=received_at,
        source_channel=input_json.get("source_channel", "unknown"),
        source_evidence_refs=list(input_json.get("source_evidence_refs") or []),
        alleged_infringer=dict(input_json.get("alleged_infringer") or {}),
        signature=dict(signature),
        statements=dict(input_json.get("statements") or {}),
        removed_or_disabled_material_location=list(
            input_json.get("removed_or_disabled_material_location") or []
        ),
        notes=input_json.get("notes"),
        created_at=_now_iso(),
        created_by=actor_id,
        updated_at=_now_iso(),
        updated_by=actor_id,
    )

    counter_notice = _apply_completeness(counter_notice)

    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_NOTICE_CREATED",
        before={},
        after=asdict(counter_notice),
        meta={
            "is_complete": counter_notice.completeness_status == "complete",
            "missing_fields": counter_notice.missing_fields,
        },
    )

    if counter_deadlines.counter_workflow_enabled() and counter_notice.state == "received":
        audit_logger.append_event(
            actor_id=actor_id,
            action="COUNTER_NOTICE_RECEIVED",
            before={},
            after=asdict(counter_notice),
            meta={"counter_notice_id": counter_notice.counter_notice_id},
        )
        counter_deadlines.create_reinstatement_deadline(counter_notice, actor_id)

    return counter_notice


def validate_counter_notice(
    counter_notice: DMCACounterNotice,
    actor_id: str,
) -> DMCACounterNotice:
    if counter_notice.completeness_status != "complete":
        raise ValueError("Counter notice is incomplete.")
    timestamp = _now_iso()
    before = asdict(counter_notice)
    updated = replace(
        counter_notice,
        state="received",
        validated_at=timestamp,
        updated_at=timestamp,
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_NOTICE_VALIDATED",
        before=before,
        after=asdict(updated),
        meta={"counter_notice_id": counter_notice.counter_notice_id},
    )
    return updated


def refresh_completeness(counter_notice: DMCACounterNotice, actor_id: str) -> DMCACounterNotice:
    updated = _apply_completeness(counter_notice)
    updated = replace(updated, updated_at=_now_iso(), updated_by=actor_id)
    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_NOTICE_COMPLETENESS_CHECKED",
        before=asdict(counter_notice),
        after=asdict(updated),
        meta={
            "is_complete": updated.completeness_status == "complete",
            "missing_fields": updated.missing_fields,
        },
    )
    if (
        counter_deadlines.counter_workflow_enabled()
        and counter_notice.state != "received"
        and updated.state == "received"
    ):
        audit_logger.append_event(
            actor_id=actor_id,
            action="COUNTER_NOTICE_RECEIVED",
            before=asdict(counter_notice),
            after=asdict(updated),
            meta={"counter_notice_id": updated.counter_notice_id},
        )
        counter_deadlines.create_reinstatement_deadline(updated, actor_id)
    return updated


def update_deadlines(
    counter_notice: DMCACounterNotice,
    actor_id: str,
    policy: Dict[str, Any],
    restoration_window: Dict[str, Any],
) -> DMCACounterNotice:
    updated = replace(
        counter_notice,
        deadline_policy_applied=policy,
        restoration_window=restoration_window,
        updated_at=_now_iso(),
        updated_by=actor_id,
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="DEADLINES_COMPUTED",
        before=asdict(counter_notice),
        after=asdict(updated),
        meta={
            "policy": policy,
            "estimated_from": restoration_window.get("estimated_from"),
            "restoration_window": restoration_window,
        },
    )
    return updated


def new_counter_notice_id() -> str:
    return str(uuid.uuid4())
