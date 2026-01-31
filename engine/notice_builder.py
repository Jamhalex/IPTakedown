"""Canonical DMCA notice builder with safety gates and lifecycle transitions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import uuid
from typing import Any, Dict, List, Optional, Tuple

from engine import audit_logger, evidence_engine, notice_store, ops_index, rights_registry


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
    evidence_ids: List[str] = field(default_factory=list)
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
    legal_assertions: Dict[str, Any] = field(default_factory=dict)
    client_id: Optional[str] = None
    work_id: Optional[str] = None
    authority_id: Optional[str] = None
    matter_id: Optional[str] = None
    discovery_item_ids: List[str] = field(default_factory=list)
    match_pair_ids: List[str] = field(default_factory=list)
    signature: Optional[Dict[str, Any]] = None
    official_at: Optional[str] = None
    parent_notice_id: Optional[str] = None
    supersedes_notice_id: Optional[str] = None
    rejection_context: Optional[Dict[str, Any]] = None
    rejection_history: List[Dict[str, Any]] = field(default_factory=list)
    approved_by: Optional[str] = None
    repeat_infringer_alert: Optional[Dict[str, Any]] = None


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


NOTICE_STATES = {"draft", "in_review", "rejected", "approved", "sent"}

IMMUTABLE_CONTENT_STATES = {"approved", "sent"}

REJECTION_REASON_CODES = {
    "insufficient_evidence",
    "provider_ambiguous",
    "wrong_work_identification",
    "fair_use_risk",
    "false_positive",
    "missing_required_statement",
    "bad_routing_endpoint",
    "client_authority_unclear",
    "other",
}

FOLLOW_UP_ACTIONS = {
    "revise_and_resubmit",
    "hold",
    "abandon",
    "escalate_to_attorney_review",
}

# Required good-faith checklist steps to document pre-notice investigation.
GOOD_FAITH_REQUIRED_ITEMS = {
    "authority_confirmed",
    "evidence_reviewed",
    "fair_use_considered",
}

REPEAT_INFRINGER_THRESHOLD = 3
REPEAT_INFRINGER_STATES = {"approved", "sent", "official"}


# TODO: Expand validation rules to cover statutory requirements.

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _assert_state(notice: DMCANotice, allowed: List[str], action: str) -> None:
    if notice.state not in allowed:
        raise ValueError(f"{action} requires state in {allowed}.")


def _assert_not_sent(notice: DMCANotice) -> None:
    if notice.state == "sent":
        raise ValueError("Notice is immutable once sent.")


def _validate_claim_type(claim_type: str) -> None:
    if claim_type != "copyright_infringement":
        raise ValueError("claim_type must be 'copyright_infringement'.")


def _validate_state(state: str) -> None:
    if state not in NOTICE_STATES:
        raise ValueError(f"Invalid notice state: {state}.")


def _require_good_faith_statement(statements: Dict[str, Any]) -> None:
    if not isinstance(statements, dict):
        raise ValueError("statements must be an object.")
    if statements.get("good_faith_belief") is not True:
        raise ValueError("statements.good_faith_belief must be true.")


def _validate_override_for_submission(provider_routing: Dict[str, Any]) -> None:
    status = provider_routing.get("resolution_status")
    if status == "provider_confirmed":
        return
    if status in {"provider_ambiguous", "provider_unknown"}:
        override = provider_routing.get("override")
        if not override:
            raise ValueError("Override is required for ambiguous or unknown providers.")
        reason = str(override.get("reason", "")).strip()
        if not reason:
            raise ValueError("Override reason must be provided.")
        if not override.get("selected_provider_id"):
            raise ValueError("Override selected_provider_id must be provided.")
        return
    raise ValueError("Provider routing must be confirmed or overridden before submission.")


def _has_non_ascii(value: str) -> bool:
    try:
        value.encode("ascii")
    except UnicodeEncodeError:
        return True
    return False


def _collect_ascii_warnings(context: Dict[str, Any], fields: List[str]) -> List[str]:
    warnings: List[str] = []
    for field_name in fields:
        value = context.get(field_name)
        if isinstance(value, str) and _has_non_ascii(value):
            warnings.append(field_name)
            continue
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and _has_non_ascii(item):
                    warnings.append(field_name)
                    break
    return warnings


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


def _normalize_good_faith_checklist(value: Any) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("legal_assertions.good_faith_checklist must be an array.")
    normalized: List[Dict[str, Any]] = []
    for candidate in value:
        if not isinstance(candidate, dict):
            raise ValueError("good_faith_checklist entries must be objects.")
        item = str(candidate.get("item") or "").strip()
        if not item:
            raise ValueError("good_faith_checklist.item is required.")
        confirmed = candidate.get("confirmed")
        if not isinstance(confirmed, bool):
            raise ValueError("good_faith_checklist.confirmed must be a boolean.")
        entry: Dict[str, Any] = {"item": item, "confirmed": confirmed}
        notes = candidate.get("notes")
        if notes is not None:
            entry["notes"] = str(notes)
        normalized.append(entry)
    if not normalized:
        raise ValueError("legal_assertions.good_faith_checklist requires at least one entry.")
    confirmed_items = {entry["item"] for entry in normalized if entry["confirmed"]}
    missing = sorted(GOOD_FAITH_REQUIRED_ITEMS - confirmed_items)
    if missing:
        raise ValueError(f"Missing confirmed good-faith checklist items: {', '.join(missing)}.")
    return normalized


def _normalize_fair_use_override(value: Any) -> Dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("legal_assertions.fair_use_override must be an object.")
    actor_id = str(value.get("actor_id") or "").strip()
    if not actor_id:
        raise ValueError("fair_use_override.actor_id is required.")
    reason = str(value.get("reason") or "").strip()
    if not reason:
        raise ValueError("fair_use_override.reason is required.")
    timestamp = str(value.get("timestamp") or "").strip()
    _validate_iso8601(timestamp, "legal_assertions.fair_use_override.timestamp")
    return {"actor_id": actor_id, "reason": reason, "timestamp": timestamp}


def _validate_legal_assertions(payload: Dict[str, Any], notice_id: str) -> Dict[str, Any]:
    standing_basis = str(payload.get("standing_basis") or "").strip()
    if not standing_basis:
        raise ValueError("legal_assertions.standing_basis is required.")
    checklist_payload = payload.get("good_faith_checklist")
    checklist = _normalize_good_faith_checklist(checklist_payload)
    risk_flag = payload.get("fair_use_risk_flag")
    if not isinstance(risk_flag, bool):
        raise ValueError("legal_assertions.fair_use_risk_flag must be a boolean.")
    override_payload = payload.get("fair_use_override")
    normalized_override: Dict[str, str] | None = None
    if override_payload is not None:
        normalized_override = _normalize_fair_use_override(override_payload)
    if risk_flag and not normalized_override:
        raise ValueError(
            "legal_assertions.fair_use_override is required when fair_use_risk_flag is true."
        )
    assertions = {
        "standing_basis": standing_basis,
        "good_faith_checklist": checklist,
        "fair_use_risk_flag": risk_flag,
        "fair_use_override": normalized_override,
    }
    actor = normalized_override["actor_id"] if normalized_override else "system"
    audit_logger.append_event(
        actor_id=actor,
        action="LEGAL_ASSERTIONS_RECORDED",
        before={},
        after={"notice_id": notice_id, "legal_assertions": assertions},
        meta={
            "fair_use_risk_flag": risk_flag,
            "override_logged": bool(normalized_override),
        },
    )
    if normalized_override:
        audit_logger.append_event(
            actor_id=normalized_override["actor_id"],
            action="FAIR_USE_OVERRIDE_LOGGED",
            before={},
            after={"notice_id": notice_id, "fair_use_override": normalized_override},
            meta={"standing_basis": standing_basis},
        )
    return assertions


def _assert_legal_assertions_ready(notice: DMCANotice) -> None:
    assertions = notice.legal_assertions or {}
    if not assertions:
        raise ValueError("legal_assertions are required before approval.")
    standing_basis = str(assertions.get("standing_basis") or "").strip()
    if not standing_basis:
        raise ValueError("legal_assertions.standing_basis is required before approval.")
    checklist = assertions.get("good_faith_checklist")
    if not isinstance(checklist, list) or not checklist:
        raise ValueError("legal_assertions.good_faith_checklist is required before approval.")
    confirmed_items = {entry.get("item") for entry in checklist if entry.get("confirmed") is True}
    missing = sorted(GOOD_FAITH_REQUIRED_ITEMS - confirmed_items)
    if missing:
        raise ValueError(f"Missing confirmed good-faith checklist items: {', '.join(missing)}.")
    risk_flag = assertions.get("fair_use_risk_flag")
    if risk_flag and not assertions.get("fair_use_override"):
        raise ValueError(
            "legal_assertions.fair_use_override is required when fair_use_risk_flag is true."
        )


def _repeat_identity_key_from_notice(
    notice: DMCANotice,
) -> Tuple[str, Tuple[str, ...]]:
    provider_id = str((notice.provider_routing or {}).get("provider_id") or "")
    locations = sorted(str(loc or "").strip() for loc in notice.infringing_locations or [])
    locations = tuple(loc for loc in locations if loc)
    return (provider_id, locations)


def _repeat_identity_key_from_record(record: Dict[str, Any]) -> Tuple[str, Tuple[str, ...]]:
    routing = record.get("provider_routing") or {}
    provider_id = str(routing.get("provider_id") or "")
    locations_raw = record.get("infringing_locations") or []
    locations = sorted(str(loc or "").strip() for loc in locations_raw)
    locations = tuple(loc for loc in locations if loc)
    return (provider_id, locations)


def _count_valid_repeat_notices(
    identity_key: Tuple[str, Tuple[str, ...]], base_dir: str
) -> int:
    try:
        index = ops_index.load_ops_index(base_dir=base_dir)
    except Exception:
        return 0
    count = 0
    for record in index.notices.values():
        state = str(record.get("state") or "").lower()
        if state not in REPEAT_INFRINGER_STATES:
            continue
        if _repeat_identity_key_from_record(record) == identity_key:
            count += 1
    return count


def _apply_repeat_infringer_flag(notice: DMCANotice, base_dir: str) -> DMCANotice:
    identity_key = _repeat_identity_key_from_notice(notice)
    if not identity_key[1]:
        return notice
    existing = _count_valid_repeat_notices(identity_key, base_dir)
    total = existing + 1
    if total < REPEAT_INFRINGER_THRESHOLD:
        return notice
    alert = {
        "provider_id": identity_key[0],
        "infringing_locations": list(identity_key[1]),
        "count": total,
    }
    updated = replace(notice, repeat_infringer_alert=alert)
    if total == REPEAT_INFRINGER_THRESHOLD:
        audit_logger.append_event(
            actor_id=notice.approved_by or "system",
            action="REPEAT_INFRINGER_THRESHOLD_REACHED",
            before=asdict(notice),
            after=asdict(updated),
            meta=alert,
        )
    return updated

def _validate_rejection_context(context: Dict[str, Any]) -> None:
    reason_code = context.get("reason_code")
    if reason_code not in REJECTION_REASON_CODES:
        raise ValueError("rejection_context.reason_code is invalid.")
    reason_summary = str(context.get("reason_summary", "")).strip()
    if not reason_summary:
        raise ValueError("rejection_context.reason_summary is required.")
    follow_up_action = context.get("follow_up_action")
    if follow_up_action not in FOLLOW_UP_ACTIONS:
        raise ValueError("rejection_context.follow_up_action is invalid.")
    entered_by = context.get("entered_by")
    if not entered_by:
        raise ValueError("rejection_context.entered_by is required.")
    _validate_iso8601(str(context.get("entered_at", "")), "rejection_context.entered_at")


def _normalize_id_list(values: Any, field_name: str) -> List[str]:
    if values is None:
        return []
    if isinstance(values, list):
        cleaned = [str(value).strip() for value in values if str(value).strip()]
    else:
        cleaned = [str(values).strip()] if str(values).strip() else []
    if any(not value for value in cleaned):
        raise ValueError(f"{field_name} must contain non-empty ids.")
    return cleaned


def _validate_evidence_package(evidence_payload: Dict[str, Any], base_dir: str) -> List[str]:
    if not isinstance(evidence_payload, dict):
        raise ValueError("evidence_package must be an object.")
    evidence_ids = evidence_engine.extract_evidence_ids(evidence_payload)
    if not evidence_ids:
        raise ValueError("evidence_package.evidence_ids is required.")
    if evidence_payload.get("state") != "locked":
        raise ValueError("evidence_package.state must be 'locked'.")
    if not evidence_engine.verify_locked(evidence_ids, base_dir=base_dir):
        raise ValueError("Evidence must be locked in evidence engine before notice creation.")
    return evidence_ids


def notice_from_dict(data: Dict[str, Any], base_dir: str = "data") -> DMCANotice:
    _validate_state(data.get("state", "draft"))
    evidence_payload = data["evidence_package"]
    evidence_ids_raw = evidence_payload.get("evidence_ids")
    evidence_ids: List[str] = []
    if evidence_ids_raw is not None:
        if isinstance(evidence_ids_raw, list):
            evidence_ids = [
                str(item).strip() for item in evidence_ids_raw if str(item).strip()
            ]
        else:
            value = str(evidence_ids_raw).strip()
            if value:
                evidence_ids = [value]
        if evidence_ids:
            if evidence_payload.get("state") != "locked":
                raise ValueError("evidence_package.state must be 'locked'.")
            if not evidence_engine.verify_locked(evidence_ids, base_dir=base_dir):
                raise ValueError(
                    "Evidence must be locked in evidence engine before notice creation."
                )

    item_hashes = evidence_payload.get("item_hashes") or []
    if not isinstance(item_hashes, list):
        item_hashes = [item_hashes]
    item_hashes = [str(item) for item in item_hashes if str(item)]
    evidence = EvidencePackage(
        state=evidence_payload["state"],
        lock_hash=evidence_payload["lock_hash"],
        evidence_ids=evidence_ids,
        item_hashes=item_hashes,
    )
    rejection_history = list(data.get("rejection_history") or [])
    return DMCANotice(
        notice_id=data["notice_id"],
        claim_type=data["claim_type"],
        copyrighted_works=list(data["copyrighted_works"]),
        infringing_locations=list(data["infringing_locations"]),
        evidence_package=evidence,
        provider_routing=dict(data["provider_routing"]),
        statements=dict(data["statements"]),
        legal_assertions=dict(data.get("legal_assertions") or {}),
        state=data.get("state", "draft"),
        client_id=data.get("client_id"),
        work_id=data.get("work_id"),
        authority_id=data.get("authority_id"),
        matter_id=data.get("matter_id"),
        signature=data.get("signature"),
        official_at=data.get("official_at"),
        parent_notice_id=data.get("parent_notice_id"),
        supersedes_notice_id=data.get("supersedes_notice_id"),
        rejection_context=data.get("rejection_context"),
        rejection_history=rejection_history,
        approved_by=data.get("approved_by"),
        repeat_infringer_alert=data.get("repeat_infringer_alert"),
    )


def notice_to_dict(notice: DMCANotice) -> Dict[str, Any]:
    return asdict(notice)


def build_canonical_notice(input_json: Dict[str, Any], base_dir: str = "data") -> DMCANotice:
    required_fields = [
        "notice_id",
        "claim_type",
        "copyrighted_works",
        "infringing_locations",
        "evidence_package",
        "provider_routing",
        "statements",
        "legal_assertions",
        "client_id",
        "work_id",
        "authority_id",
    ]
    missing = [field for field in required_fields if field not in input_json]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")

    _validate_claim_type(input_json["claim_type"])
    _require_good_faith_statement(input_json.get("statements") or {})
    payload = dict(input_json)
    payload["legal_assertions"] = _validate_legal_assertions(
        payload["legal_assertions"], payload["notice_id"]
    )
    notice = notice_from_dict(payload, base_dir=base_dir)
    validation = rights_registry.validate_authority_reference(
        str(notice.authority_id or ""),
        str(notice.client_id or ""),
        str(notice.work_id or ""),
        "takedown",
    )
    if validation.get("status") != "PASS":
        raise ValueError(f"Authority validation failed: {validation.get('reason')}")
    audit_logger.append_event(
        actor_id="system",
        action="build_canonical_notice",
        before={},
        after=asdict(notice),
        meta={"source": "build_canonical_notice"},
    )
    return notice


def submit_for_review(notice: DMCANotice, actor_id: str) -> DMCANotice:
    _assert_not_sent(notice)
    _assert_state(notice, ["draft"], "submit_for_review")
    before = asdict(notice)
    updated = replace(notice, state="in_review")
    audit_logger.append_event(
        actor_id=actor_id,
        action="NOTICE_SUBMITTED_FOR_REVIEW",
        before=before,
        after=asdict(updated),
        meta={},
    )
    return updated


def reject_notice(notice: DMCANotice, rejection_context: Dict[str, Any]) -> DMCANotice:
    _assert_not_sent(notice)
    _assert_state(notice, ["in_review"], "reject_notice")
    _validate_rejection_context(rejection_context)
    rejection_context = dict(rejection_context)
    history = list(notice.rejection_history)
    history.append(rejection_context)
    before = asdict(notice)
    updated = replace(
        notice,
        state="rejected",
        rejection_context=rejection_context,
        rejection_history=history,
    )
    ascii_warnings = _collect_ascii_warnings(
        rejection_context,
        ["reason_summary", "details", "requested_changes", "risk_flags"],
    )
    audit_logger.append_event(
        actor_id=rejection_context.get("entered_by"),
        action="NOTICE_REJECTED",
        before=before,
        after=asdict(updated),
        meta={
            "reason_code": rejection_context.get("reason_code"),
            "follow_up_action": rejection_context.get("follow_up_action"),
            "ascii_warning_fields": ascii_warnings,
        },
    )
    return updated


def sign_notice(notice: DMCANotice, actor_id: str, signature: Dict[str, Any]) -> DMCANotice:
    _assert_not_sent(notice)
    _assert_state(notice, ["in_review"], "sign_notice")
    _validate_signature(signature)
    if signature.get("signed_by") != actor_id:
        raise ValueError("Signature signed_by must match actor_id.")
    before = asdict(notice)
    updated = replace(notice, state="signed", signature=dict(signature))
    ascii_warnings = _collect_ascii_warnings(signature, ["signature_text"])
    audit_logger.append_event(
        actor_id=actor_id,
        action="NOTICE_SIGNED",
        before=before,
        after=asdict(updated),
        meta={"ascii_warning_fields": ascii_warnings},
    )
    return updated


def promote_to_official(notice: DMCANotice, actor_id: str) -> DMCANotice:
    _assert_not_sent(notice)
    _assert_state(notice, ["signed"], "promote_to_official")
    before = asdict(notice)
    updated = replace(notice, state="official", official_at=_now_iso())
    audit_logger.append_event(
        actor_id=actor_id,
        action="NOTICE_PROMOTED_TO_OFFICIAL",
        before=before,
        after=asdict(updated),
        meta={},
    )
    return updated


def approve_notice(
    notice: DMCANotice, attorney_id: str, base_dir: str = "data"
) -> DMCANotice:
    _assert_not_sent(notice)
    _assert_state(notice, ["in_review"], "approve_notice")
    _assert_legal_assertions_ready(notice)
    _validate_claim_type(notice.claim_type)
    if notice.evidence_package.state != "locked":
        raise ValueError("Evidence must be locked before approval.")
    evidence_ids = evidence_engine.extract_evidence_ids(asdict(notice.evidence_package))
    if evidence_ids and not evidence_engine.verify_locked(evidence_ids, base_dir=base_dir):
        raise ValueError("Evidence must be locked in evidence engine before approval.")
    before = asdict(notice)
    updated = replace(notice, state="approved", approved_by=attorney_id)
    audit_logger.append_event(
        actor_id=attorney_id,
        action="NOTICE_APPROVED",
        before=before,
        after=asdict(updated),
        meta={},
    )
    return _apply_repeat_infringer_flag(updated, base_dir)


def mark_notice_sent(
    notice: DMCANotice, actor_id: str, transmission_job_id: Optional[str] = None
) -> DMCANotice:
    _assert_state(notice, ["approved"], "mark_notice_sent")
    before = asdict(notice)
    updated = replace(notice, state="sent")
    audit_logger.append_event(
        actor_id=actor_id,
        action="NOTICE_SENT",
        before=before,
        after=asdict(updated),
        meta={"transmission_job_id": transmission_job_id},
    )
    return updated


def build_submission_payload(notice: DMCANotice, provider: Dict[str, Any]) -> Dict[str, Any]:
    _assert_not_sent(notice)
    if notice.state != "approved":
        raise ValueError("Notice must be approved before building payload.")
    if not notice.approved_by:
        raise ValueError("approved_by is required for approved notice submissions.")
    _validate_override_for_submission(notice.provider_routing)

    payload = {
        "notice_id": notice.notice_id,
        "provider_id": provider.get("provider_id"),
        "adapter_id": notice.provider_routing.get("adapter_id"),
        "claim_type": notice.claim_type,
        "copyrighted_works": notice.copyrighted_works,
        "infringing_locations": notice.infringing_locations,
        "statements": notice.statements,
    }
    before = asdict(notice)
    audit_logger.append_event(
        actor_id="system",
        action="build_submission_payload",
        before=before,
        after=asdict(notice),
        meta={"provider_id": provider.get("provider_id")},
    )
    return {"notice": asdict(notice), "payload": payload}


def create_new_draft(
    from_notice_id: str,
    actor_id: str,
    attorney_input_json: Dict[str, Any],
    generation_reason: str,
    supersede: bool = False,
) -> DMCANotice:
    reason = str(generation_reason or "").strip()
    if not reason:
        raise ValueError("generation_reason is required.")

    source_data = notice_store.load_notice(from_notice_id)
    source_notice = notice_from_dict(source_data)

    updates: Dict[str, Any] = {}
    for field_name in (
        "copyrighted_works",
        "infringing_locations",
        "statements",
        "provider_routing",
    ):
        if field_name in attorney_input_json:
            updates[field_name] = attorney_input_json[field_name]

    new_notice_id = str(uuid.uuid4())
    new_notice = replace(
        source_notice,
        notice_id=new_notice_id,
        state="draft",
        signature=None,
        official_at=None,
        parent_notice_id=from_notice_id,
        supersedes_notice_id=from_notice_id if supersede else None,
        rejection_context=None,
        rejection_history=[],
        approved_by=None,
        **updates,
    )

    audit_logger.append_event(
        actor_id=actor_id,
        action="DRAFT_REGENERATED",
        before=asdict(source_notice),
        after=asdict(new_notice),
        meta={
            "generation_reason": reason,
            "parent_notice_id": from_notice_id,
            "ascii_warning_fields": ["generation_reason"] if _has_non_ascii(reason) else [],
        },
    )

    notice_store.save_notice(new_notice)

    if supersede:
        if source_notice.state in IMMUTABLE_CONTENT_STATES:
            raise ValueError("Cannot supersede an immutable notice.")
        superseded = replace(source_notice, state="superseded")
        notice_store.save_notice(superseded)
        audit_logger.append_event(
            actor_id=actor_id,
            action="NOTICE_SUPERSEDED",
            before=asdict(source_notice),
            after=asdict(superseded),
            meta={"superseded_by": new_notice_id},
        )

    return new_notice
