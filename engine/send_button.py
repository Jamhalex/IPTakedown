"""Manual send button workflow for approved notices (no transmission)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional
import uuid

from engine import adapter_selector, audit_logger, evidence_engine, legal_actions, notice_builder
from engine import notice_store, outbox, payload_builder, provider_registry
from engine import readiness_check, rights_registry, send_button_store


@dataclass
class SendIntent:
    send_id: str
    notice_id: str
    provider_id: str
    routed_method: str
    routed_destination: str
    payload_hash_sha256: str
    provider_identifier: str
    created_at: str
    created_by: str
    status: str
    outbox_path: str
    receipt: Optional[Dict[str, Any]] = None
    confirmed_at: Optional[str] = None
    audit_meta: Optional[Dict[str, Any]] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _outbox_root(base_dir: str) -> Path:
    if base_dir == "data":
        path = _root_dir() / "data" / "outbox"
    else:
        path = Path(base_dir) / "outbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _write_text(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8") as handle:
        handle.write(content)


def _payload_to_field(payload: Dict[str, Any]) -> Optional[str]:
    if payload.get("to"):
        return str(payload.get("to"))
    parts = payload.get("parts")
    if isinstance(parts, list) and parts:
        part = parts[0]
        if isinstance(part, dict) and part.get("to"):
            return str(part.get("to"))
    return None


def _require_notice_ready(notice: Dict[str, Any], base_dir: str) -> None:
    if notice.get("state") != "approved":
        raise ValueError("Notice must be approved before sending.")
    evidence_state = (notice.get("evidence_package") or {}).get("state")
    if evidence_state != "locked":
        raise ValueError("Evidence must be locked before sending.")
    evidence_ids = evidence_engine.extract_evidence_ids(notice.get("evidence_package") or {})
    if evidence_ids and not evidence_engine.verify_locked(evidence_ids, base_dir=base_dir):
        raise ValueError("Evidence must be locked in evidence engine before sending.")
    authority_check = rights_registry.validate_authority_reference(
        str(notice.get("authority_id") or ""),
        str(notice.get("client_id") or ""),
        str(notice.get("work_id") or ""),
        "takedown",
    )
    if authority_check.get("status") != "PASS":
        raise ValueError(f"Authority validation failed: {authority_check.get('reason')}")
    notice_builder._validate_override_for_submission(notice.get("provider_routing") or {})


def _resolve_provider_id(notice: Dict[str, Any]) -> str:
    routing = notice.get("provider_routing") or {}
    override = routing.get("override") or {}
    provider_id = routing.get("provider_id") or override.get("selected_provider_id")
    if provider_id:
        return str(provider_id)
    raise ValueError("provider_id is required before sending.")


def _adapter_method_for_id(adapter_id: str) -> Optional[str]:
    if not adapter_id:
        return None
    try:
        records = adapter_selector._load_registry()
    except Exception:
        return None
    for record in records:
        if record.get("adapter_id") == adapter_id:
            return record.get("method")
    return None


def _select_method(notice: Dict[str, Any], provider: Dict[str, Any]) -> str:
    routing = notice.get("provider_routing") or {}
    override = routing.get("override") or {}
    provider_override = notice.get("provider_override") or {}
    if not isinstance(provider_override, dict):
        provider_override = {}

    method = (
        provider_override.get("selected_submission_method")
        or provider_override.get("method")
        or override.get("selected_submission_method")
        or routing.get("method")
    )
    if not method:
        adapter_id = (
            provider_override.get("adapter")
            or provider_override.get("adapter_id")
            or routing.get("adapter_id")
        )
        method = _adapter_method_for_id(str(adapter_id or ""))
    if not method:
        methods = provider.get("submission_methods") or []
        if isinstance(methods, list) and methods:
            method = methods[0]
    if not method:
        raise ValueError("Unable to determine routing method.")
    return str(method)


def _provider_identifier(notice: Dict[str, Any]) -> str:
    routing = notice.get("provider_routing") or {}
    identifier = routing.get("provider_identifier") or notice.get("provider_identifier")
    cleaned = str(identifier or "").strip()
    if not cleaned:
        raise ValueError("provider_identifier must be set before sending.")
    return cleaned


def _routed_destination(
    method: str, payload: Dict[str, Any], provider: Dict[str, Any]
) -> str:
    if method == "email":
        destination = _payload_to_field(payload) or provider.get("contact_email")
        if not destination:
            raise ValueError("Unable to determine email destination.")
        return str(destination)
    if method == "web_form":
        destination = (
            provider.get("web_form_url")
            or provider.get("form_url")
            or provider.get("submission_url")
            or provider.get("contact_url")
        )
        return str(destination or "manual_portal")
    return "manual_portal"


def _destination_hash(destination: str) -> str:
    return hashlib.sha256(destination.encode("utf-8")).hexdigest()


def _payload_hash(path: Path) -> str:
    if not path.exists():
        raise ValueError(f"Missing payload file: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_instructions(
    send_id: str,
    method: str,
    destination: str,
    provider_identifier: str,
    payload_filename: str,
    method_instructions: str,
) -> str:
    lines = [
        "Send Packet Checklist",
        "",
        f"Where to send: {destination}",
        f"Identifier to include: {provider_identifier}",
        f"Attach: {payload_filename}",
        "",
        "After sending, run confirm-send with receipt.",
    ]
    if method_instructions:
        lines.extend(["", "Method Details:", method_instructions])
    lines.extend(["", f"Send ID: {send_id}", f"Method: {method}"])
    return "\n".join(lines)


def _receipt_identifier(receipt: Dict[str, Any]) -> str:
    for key in (
        "receipt_id",
        "message_id",
        "confirmation_ref",
        "tracking_number",
        "confirmation_id",
    ):
        value = receipt.get(key)
        if str(value or "").strip():
            return str(value)
    return ""


def press_send(
    notice_id: str, actor_id: str, base_dir: Optional[str] = None
) -> Dict[str, Any]:
    base_dir = base_dir or "data"
    notice = notice_store.load_notice(notice_id)
    if notice.get("state") != "approved":
        raise ValueError("Notice must be approved before sending.")

    legal_actions.ensure_notice_draft_action(
        notice_id, notice, actor_id, base_dir=base_dir
    )

    readiness = readiness_check.run_readiness_check(
        base_dir=base_dir,
        registry_dir=str(provider_registry._registry_dir()),
    )
    if readiness.get("status") != "PASS":
        raise ValueError(f"Readiness check failed: {readiness.get('status')}")

    _require_notice_ready(notice, base_dir=base_dir)

    provider_id = _resolve_provider_id(notice)
    provider = provider_registry.load_provider(provider_id)
    method = _select_method(notice, provider)
    adapter_selector.select_adapter(provider_id, method)
    provider_identifier = _provider_identifier(notice)

    context = payload_builder.build_payload_context(notice_id, method, preview=False)
    adapter_result = context["adapter_result"]
    packet = context["review_packet"]

    send_id = str(uuid.uuid4())
    outbox_dir = _outbox_root(base_dir) / send_id
    outbox_dir.mkdir(parents=True, exist_ok=True)

    payload_path = outbox_dir / "payload.json"
    provider_payload_path = outbox_dir / "provider_payload.json"
    review_packet_path = outbox_dir / "review_packet.json"
    routing_path = outbox_dir / "routing.json"
    instructions_path = outbox_dir / "instructions.txt"

    _write_json(payload_path, adapter_result.payload)
    _write_json(provider_payload_path, adapter_result.payload)
    _write_json(review_packet_path, packet)

    method_instructions = ""
    if method == "email":
        draft_paths = outbox._write_email_drafts(outbox_dir, adapter_result.payload)
        method_instructions = outbox._build_email_instructions(adapter_result.payload, draft_paths)
    elif method == "web_form":
        form_url = (
            provider.get("web_form_url")
            or provider.get("form_url")
            or provider.get("submission_url")
            or provider.get("contact_url")
        )
        form_fields_path = outbox_dir / "form_fields.json"
        _write_json(form_fields_path, {"form_url": form_url, "fields": adapter_result.payload})
        method_instructions = outbox._build_form_instructions(adapter_result.payload, str(form_url or ""))

    routed_destination = _routed_destination(method, adapter_result.payload, provider)
    payload_hash = _payload_hash(provider_payload_path)
    routing_payload = {
        "notice_id": notice_id,
        "send_id": send_id,
        "provider_id": provider_id,
        "routed_method": method,
        "routed_destination": routed_destination,
        "provider_identifier": provider_identifier,
        "payload_hash_sha256": payload_hash,
    }
    _write_json(routing_path, routing_payload)

    instructions = _build_instructions(
        send_id=send_id,
        method=method,
        destination=routed_destination,
        provider_identifier=provider_identifier,
        payload_filename="payload.json",
        method_instructions=method_instructions,
    )
    _write_text(instructions_path, instructions)

    intent = SendIntent(
        send_id=send_id,
        notice_id=notice_id,
        provider_id=provider_id,
        routed_method=method,
        routed_destination=routed_destination,
        payload_hash_sha256=payload_hash,
        provider_identifier=provider_identifier,
        created_at=_now_iso(),
        created_by=actor_id,
        status="queued",
        outbox_path=str(outbox_dir),
        receipt=None,
        confirmed_at=None,
        audit_meta={
            "destination_hash": _destination_hash(routed_destination),
            "payload_hash_sha256": payload_hash,
        },
    )
    send_button_store.create_intent(intent, base_dir=base_dir)

    audit_logger.append_event(
        actor_id=actor_id,
        action="SEND_INTENT_CREATED",
        before={},
        after={"send_id": send_id, "notice_id": notice_id},
        meta={
            "notice_id": notice_id,
            "send_id": send_id,
            "provider_id": provider_id,
            "routed_method": method,
            "routed_destination": routed_destination,
            "destination_hash": _destination_hash(routed_destination),
            "payload_hash": payload_hash,
            "payload_hash_sha256": payload_hash,
        },
    )

    return {
        "send_id": send_id,
        "notice_id": notice_id,
        "payload_hash_sha256": payload_hash,
        "routing": {
            "provider_id": provider_id,
            "routed_method": method,
            "routed_destination": routed_destination,
            "provider_identifier": provider_identifier,
        },
        "outbox_path": str(outbox_dir),
        "status": "queued",
    }


def confirm_sent(
    send_id: str,
    actor_id: str,
    receipt_payload: Dict[str, Any],
    base_dir: Optional[str] = None,
) -> Dict[str, Any]:
    base_dir = base_dir or "data"
    try:
        intent = send_button_store.get_intent(send_id, base_dir=base_dir)
    except FileNotFoundError as exc:
        raise ValueError(
            f"No send intent found for send_id {send_id}. Run press-send first."
        ) from exc
    if intent.get("status") != "queued":
        status = intent.get("status")
        raise ValueError(
            f"Send intent must be queued before confirmation (status: {status})."
        )

    notice_id = str(intent.get("notice_id") or "")
    notice = notice_store.load_notice(notice_id)
    if notice.get("state") != "approved":
        raise ValueError("Notice must be approved before confirming send.")

    guard = legal_actions.require_approval_for_notice_send(
        notice_id, notice, actor_id, base_dir=base_dir
    )

    if not isinstance(receipt_payload, dict):
        raise ValueError("receipt_payload must be a JSON object.")

    confirmed_at = _now_iso()
    outbox_path = intent.get("outbox_path")
    outbox_dir = Path(outbox_path) if outbox_path else _outbox_root(base_dir) / send_id
    receipt_path = outbox_dir / "receipt.json"
    _write_json(receipt_path, receipt_payload)

    updated_intent = send_button_store.update_intent_status(
        send_id,
        "confirmed",
        base_dir=base_dir,
        receipt=receipt_payload,
        confirmed_at=confirmed_at,
    )

    if guard.approval_id:
        legal_actions.record_notice_sent_action(
            notice_id, notice, actor_id, base_dir=base_dir
        )

    receipt_id = _receipt_identifier(receipt_payload)
    receipt_summary = {
        "receipt_id": receipt_id or None,
        "type": receipt_payload.get("type"),
        "sent_at": receipt_payload.get("sent_at")
        or receipt_payload.get("submitted_at")
        or receipt_payload.get("mailed_at"),
    }

    before = dict(notice)
    updated_notice = dict(notice)
    updated_notice["state"] = "sent"
    updated_notice["sent_at"] = confirmed_at
    updated_notice["send_confirmation"] = {
        "send_id": send_id,
        "provider_id": updated_intent.get("provider_id"),
        "routed_method": updated_intent.get("routed_method"),
        "routed_destination": updated_intent.get("routed_destination"),
        "provider_identifier": updated_intent.get("provider_identifier"),
        "payload_hash_sha256": updated_intent.get("payload_hash_sha256"),
        "receipt_ref": str(receipt_path),
        "receipt_summary": receipt_summary,
        "confirmed_at": confirmed_at,
    }
    notice_store.save_notice(updated_notice)

    audit_logger.append_event(
        actor_id=actor_id,
        action="NOTICE_SENT",
        before=before,
        after=updated_notice,
        meta={
            "send_id": send_id,
            "notice_id": notice_id,
            "provider_id": updated_intent.get("provider_id"),
            "routed_destination": updated_intent.get("routed_destination"),
            "payload_hash": updated_intent.get("payload_hash_sha256"),
            "payload_hash_sha256": updated_intent.get("payload_hash_sha256"),
        },
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="SEND_CONFIRMED",
        before=intent,
        after=updated_intent,
        meta={
            "send_id": send_id,
            "notice_id": notice_id,
            "provider_id": updated_intent.get("provider_id"),
            "routed_destination": updated_intent.get("routed_destination"),
            "payload_hash": updated_intent.get("payload_hash_sha256"),
            "payload_hash_sha256": updated_intent.get("payload_hash_sha256"),
        },
    )

    confirmation_summary = {
        "notice_id": notice_id,
        "send_id": send_id,
        "provider_id": updated_intent.get("provider_id"),
        "routed_method": updated_intent.get("routed_method"),
        "routed_destination": updated_intent.get("routed_destination"),
        "payload_hash_sha256": updated_intent.get("payload_hash_sha256"),
        "receipt_id": receipt_id or None,
        "confirmed_at": confirmed_at,
    }

    return {
        "status": "SEND_CONFIRMED",
        "notice_id": notice_id,
        "send_id": send_id,
        "provider_id": updated_intent.get("provider_id"),
        "routed_method": updated_intent.get("routed_method"),
        "routed_destination": updated_intent.get("routed_destination"),
        "provider_identifier": updated_intent.get("provider_identifier"),
        "payload_hash_sha256": updated_intent.get("payload_hash_sha256"),
        "timestamp": confirmed_at,
        "receipt_id": receipt_id or None,
        "receipt_summary": receipt_summary,
        "confirmation_summary": confirmation_summary,
    }
