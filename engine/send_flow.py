"""Send flow convenience helpers (manual-first)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import audit_logger, evidence_engine, legal_actions, notice_builder, notice_store, outbox
from engine import rights_registry
from engine import provider_registry, transmission, transmission_store


ACTIVE_JOB_STATES = {"ready_for_manual", "sent_pending_receipt", "queued"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _transmissions_dir_for_base(base_dir: str) -> Path:
    if base_dir == "data":
        return transmission_store._transmissions_dir()
    return Path(base_dir) / "transmissions"


def _load_job_from_path(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"Transmission job is invalid: {path}")
    return payload


def find_active_job_for_notice(
    notice_id: str, method: str, base_dir: str = "data"
) -> Optional[Dict[str, Any]]:
    transmissions_dir = _transmissions_dir_for_base(base_dir)
    if not transmissions_dir.exists():
        return None
    for path in sorted(transmissions_dir.glob("*.json")):
        job = _load_job_from_path(path)
        if str(job.get("notice_id") or "") != notice_id:
            continue
        if str(job.get("method") or "") != method:
            continue
        if str(job.get("state") or "") not in ACTIVE_JOB_STATES:
            continue
        return job
    return None


def _payload_hash(path: Path) -> str:
    if not path.exists():
        raise ValueError(f"Missing provider payload: {path}")
    content = path.read_bytes()
    return hashlib.sha256(content).hexdigest()


def _load_review_packet(outbox_path: Path) -> Dict[str, Any]:
    review_path = outbox_path / "review_packet.json"
    if not review_path.exists():
        raise ValueError("Missing review_packet.json in outbox.")
    with review_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("review_packet.json is invalid.")
    return payload


def _load_provider_payload(outbox_path: Path) -> Dict[str, Any]:
    payload_path = outbox_path / "provider_payload.json"
    if not payload_path.exists():
        raise ValueError("Missing provider_payload.json in outbox.")
    with payload_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("provider_payload.json is invalid.")
    return payload


def _payload_to_field(payload: Dict[str, Any]) -> Optional[str]:
    if payload.get("to"):
        return str(payload.get("to"))
    parts = payload.get("parts")
    if isinstance(parts, list) and parts:
        part = parts[0]
        if isinstance(part, dict) and part.get("to"):
            return str(part.get("to"))
    return None


def _parse_to_from_eml(eml_path: Path) -> Optional[str]:
    if not eml_path.exists():
        return None
    with eml_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                break
            if line.lower().startswith("to:"):
                return line.split(":", 1)[1].strip()
    return None


def _outbox_path_for_job(job: Dict[str, Any]) -> Path:
    send_plan = job.get("send_plan") or {}
    outbox_paths = send_plan.get("outbox_paths") or {}
    root = outbox_paths.get("root")
    if root:
        return Path(root)
    return outbox._outbox_root() / str(job.get("job_id"))


def _routed_destination(method: str, outbox_path: Path) -> str:
    if method == "email":
        eml_path = outbox_path / "notice.eml"
        destination = _parse_to_from_eml(eml_path)
        if not destination:
            payload = _load_provider_payload(outbox_path)
            destination = _payload_to_field(payload)
        if not destination:
            raise ValueError("Unable to determine email destination.")
        return destination
    form_path = outbox_path / "form_fields.json"
    if not form_path.exists():
        raise ValueError("Missing form_fields.json in outbox.")
    with form_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("form_fields.json is invalid.")
    form_url = payload.get("form_url")
    if not form_url:
        raise ValueError("form_url missing in form_fields.json.")
    return str(form_url)


def _override_reason(notice: Dict[str, Any]) -> Optional[str]:
    routing = notice.get("provider_routing") or {}
    override = routing.get("override") or {}
    reason = str(override.get("reason") or "").strip()
    return reason or None


def _require_notice_ready(notice: Dict[str, Any]) -> None:
    if notice.get("state") != "approved":
        raise ValueError("Notice must be approved before sending.")
    if not notice.get("approved_by"):
        raise ValueError("approved_by is required before sending.")
    evidence_state = (notice.get("evidence_package") or {}).get("state")
    if evidence_state != "locked":
        raise ValueError("Evidence must be locked before sending.")
    evidence_ids = evidence_engine.extract_evidence_ids(notice.get("evidence_package") or {})
    if evidence_ids and not evidence_engine.verify_locked(evidence_ids):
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


def _adapter_metadata(review_packet: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
    adapter = review_packet.get("adapter") or {}
    adapter_id = adapter.get("adapter_id") or job.get("adapter_id")
    adapter_version = adapter.get("version")
    return {"adapter_id": adapter_id, "adapter_version": adapter_version}


def _provider_display_name(provider_id: str) -> Optional[str]:
    try:
        provider = provider_registry.load_provider(provider_id)
    except Exception:
        return None
    return provider.get("legal_name")


def _warnings_from_review_packet(review_packet: Dict[str, Any]) -> List[str]:
    warnings = review_packet.get("warnings") or []
    if isinstance(warnings, list):
        return [str(item) for item in warnings]
    return []


def build_send_intent_payload(
    job: Dict[str, Any],
    outbox_path: str,
    provider_destination: str,
    payload_hash: str,
    adapter_id: Optional[str],
    adapter_version: Optional[str],
    warnings: List[str],
    override_reason: Optional[str],
) -> Dict[str, Any]:
    return {
        "notice_id": job.get("notice_id"),
        "job_id": job.get("job_id"),
        "provider_id": job.get("provider_id"),
        "provider_display_name": _provider_display_name(str(job.get("provider_id") or "")),
        "method": job.get("method"),
        "routed_destination": provider_destination,
        "adapter": {"id": adapter_id, "version": adapter_version},
        "payload_hash_sha256": payload_hash,
        "warnings": warnings,
        "override_reason": override_reason,
        "outbox_path": outbox_path,
        "next_steps": [
            "Open the outbox artifacts and transmit manually.",
            "Capture a receipt or confirmation reference.",
            "Confirm receipt to mark the notice as sent.",
        ],
        "state_snapshot": {
            "notice_state": None,
            "job_state": job.get("state"),
        },
    }


def build_send_final_payload(
    job: Dict[str, Any],
    routed_destination: str,
    receipt: Dict[str, Any],
    payload_hash: str,
    adapter_id: Optional[str],
    adapter_version: Optional[str],
) -> Dict[str, Any]:
    sent_at = (
        receipt.get("sent_at")
        or receipt.get("submitted_at")
        or receipt.get("mailed_at")
    )
    return {
        "status": "SENT_CONFIRMED",
        "notice_id": job.get("notice_id"),
        "job_id": job.get("job_id"),
        "provider_id": job.get("provider_id"),
        "method": job.get("method"),
        "routed_destination": routed_destination,
        "sent_at": sent_at,
        "receipt": receipt,
        "adapter": {"id": adapter_id, "version": adapter_version},
        "payload_hash_sha256": payload_hash,
        "state_snapshot": {
            "notice_state": None,
            "job_state": job.get("state"),
        },
    }


def queue_or_resume_send(
    notice_id: str, method: str, actor_id: str
) -> Dict[str, Any]:
    notice = notice_store.load_notice(notice_id)
    _require_notice_ready(notice)

    legal_actions.ensure_notice_draft_action(
        notice_id, notice, actor_id, base_dir="data"
    )

    job = find_active_job_for_notice(notice_id, method)
    outbox_path = None

    if job:
        outbox_path = _outbox_path_for_job(job)
        audit_logger.append_event(
            actor_id=actor_id,
            action="SEND_FLOW_RESUMED",
            before={},
            after={"job_id": job.get("job_id"), "notice_id": notice_id},
            meta={
                "notice_id": notice_id,
                "job_id": job.get("job_id"),
                "provider_id": job.get("provider_id"),
                "method": job.get("method"),
            },
        )
    else:
        job_id, outbox_dir = outbox.queue_transmission(notice_id, method, actor_id)
        job = transmission_store.load_job(job_id)
        outbox_path = Path(outbox_dir)

    if outbox_path is None:
        raise ValueError("Outbox path unavailable.")

    review_packet = _load_review_packet(outbox_path)
    adapter_meta = _adapter_metadata(review_packet, job)
    payload_path = outbox_path / "provider_payload.json"
    payload_hash = _payload_hash(payload_path)
    routed_destination = _routed_destination(str(job.get("method")), outbox_path)
    warnings = _warnings_from_review_packet(review_packet)
    override_reason = _override_reason(notice)

    intent = build_send_intent_payload(
        job=job,
        outbox_path=str(outbox_path),
        provider_destination=routed_destination,
        payload_hash=payload_hash,
        adapter_id=adapter_meta.get("adapter_id"),
        adapter_version=adapter_meta.get("adapter_version"),
        warnings=warnings,
        override_reason=override_reason,
    )

    intent["state_snapshot"]["notice_state"] = notice.get("state")

    audit_logger.append_event(
        actor_id=actor_id,
        action="SEND_CONFIRMATION_VIEWED",
        before={},
        after={"job_id": job.get("job_id"), "notice_id": notice_id},
        meta={
            "notice_id": notice_id,
            "job_id": job.get("job_id"),
            "provider_id": job.get("provider_id"),
            "method": job.get("method"),
        },
    )

    return intent


def attach_receipt_and_confirm(
    job_id: str, receipt_path: str, actor_id: str
) -> Dict[str, Any]:
    receipt_payload = {}
    with open(receipt_path, "r", encoding="utf-8") as handle:
        receipt_payload = json.load(handle)
    if not isinstance(receipt_payload, dict):
        raise ValueError("receipt must be a JSON object.")

    transmission.attach_receipt(job_id, receipt_payload, actor_id)

    job = transmission_store.load_job(job_id)
    notice = notice_store.load_notice(str(job.get("notice_id")))

    outbox_path = _outbox_path_for_job(job)
    review_packet = _load_review_packet(outbox_path)
    adapter_meta = _adapter_metadata(review_packet, job)
    payload_path = outbox_path / "provider_payload.json"
    payload_hash = _payload_hash(payload_path)
    routed_destination = _routed_destination(str(job.get("method")), outbox_path)

    final_payload = build_send_final_payload(
        job=job,
        routed_destination=routed_destination,
        receipt=receipt_payload,
        payload_hash=payload_hash,
        adapter_id=adapter_meta.get("adapter_id"),
        adapter_version=adapter_meta.get("adapter_version"),
    )
    final_payload["state_snapshot"]["notice_state"] = notice.get("state")

    audit_logger.append_event(
        actor_id=actor_id,
        action="SEND_FINAL_CONFIRMED",
        before={},
        after={"job_id": job.get("job_id"), "notice_id": job.get("notice_id")},
        meta={
            "notice_id": job.get("notice_id"),
            "job_id": job.get("job_id"),
            "provider_id": job.get("provider_id"),
            "method": job.get("method"),
        },
    )

    return final_payload
