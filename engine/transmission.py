"""Transmission job model and lifecycle helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from engine import audit_logger, legal_actions, notice_builder, notice_store
from engine import transmission_store


TRANSMISSION_METHODS = {"email", "web_form", "api", "postal_mail", "fax"}
TRANSMISSION_STATES = {
    "queued",
    "ready_for_manual",
    "sent_pending_receipt",
    "completed",
    "failed",
    "canceled",
}


@dataclass
class TransmissionJob:
    job_id: str
    notice_id: str
    provider_id: str
    method: str
    adapter_id: str
    state: str
    created_by: str
    created_at: str
    send_plan: Dict[str, Any]
    receipt: Optional[Dict[str, Any]] = None
    retry_history: List[Dict[str, Any]] = field(default_factory=list)
    rate_limit_key: str = ""
    last_error: Optional[str] = None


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


def _validate_receipt(receipt: Dict[str, Any], job_method: str) -> None:
    receipt_type = receipt.get("type")
    if receipt_type not in TRANSMISSION_METHODS:
        raise ValueError("receipt.type is invalid.")
    if receipt_type != job_method:
        raise ValueError("receipt.type must match job method.")

    timestamp_field = None
    for field in ("sent_at", "submitted_at", "mailed_at"):
        if receipt.get(field):
            timestamp_field = field
            break
    if not timestamp_field:
        raise ValueError("receipt must include sent_at, submitted_at, or mailed_at.")
    _validate_iso8601(str(receipt.get(timestamp_field)), f"receipt.{timestamp_field}")

    identifiers = [
        receipt.get("message_id"),
        receipt.get("confirmation_ref"),
        receipt.get("tracking_number"),
        receipt.get("confirmation_id"),
    ]
    if not any(str(identifier or "").strip() for identifier in identifiers):
        raise ValueError(
            "receipt must include message_id, confirmation_ref, tracking_number, or confirmation_id."
        )


def attach_receipt(job_id: str, receipt_json: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
    job = transmission_store.load_job(job_id)
    if job.get("state") in {"completed", "canceled"}:
        raise ValueError("Cannot attach receipt to completed or canceled job.")

    receipt = dict(receipt_json or {})
    _validate_receipt(receipt, str(job.get("method")))

    notice_data = notice_store.load_notice(str(job.get("notice_id")))
    legal_actions.require_approval_for_notice_send(
        str(job.get("notice_id")), notice_data, actor_id, base_dir="data"
    )
    notice = notice_builder.notice_from_dict(notice_data)
    updated_notice = notice_builder.mark_notice_sent(
        notice, actor_id=actor_id, transmission_job_id=job_id
    )
    notice_store.save_notice(updated_notice)

    legal_actions.record_notice_sent_action(
        str(job.get("notice_id")), notice_data, actor_id, base_dir="data"
    )

    before = dict(job)
    job["receipt"] = receipt
    job["state"] = "completed"
    job["last_error"] = None
    transmission_store.save_job(job)

    audit_logger.append_event(
        actor_id=actor_id,
        action="TRANSMISSION_RECEIPT_ATTACHED",
        before=before,
        after=job,
        meta={"job_id": job_id, "notice_id": job.get("notice_id")},
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="TRANSMISSION_COMPLETED",
        before=before,
        after=job,
        meta={"job_id": job_id, "notice_id": job.get("notice_id")},
    )
    return job


def cancel_job(job_id: str, reason: str, actor_id: str) -> Dict[str, Any]:
    cleaned = str(reason or "").strip()
    if not cleaned:
        raise ValueError("reason is required to cancel a transmission job.")
    job = transmission_store.load_job(job_id)
    if job.get("state") == "completed":
        raise ValueError("Cannot cancel a completed job.")

    before = dict(job)
    job["state"] = "canceled"
    job["last_error"] = cleaned
    transmission_store.save_job(job)

    audit_logger.append_event(
        actor_id=actor_id,
        action="TRANSMISSION_JOB_CANCELED",
        before=before,
        after=job,
        meta={"job_id": job_id, "reason": cleaned},
    )
    return job


def request_retry(job_id: str, retry_reason: str, actor_id: str) -> Dict[str, Any]:
    cleaned = str(retry_reason or "").strip()
    if not cleaned:
        raise ValueError("retry_reason is required to retry a transmission job.")
    job = transmission_store.load_job(job_id)
    if job.get("state") == "completed":
        raise ValueError("Cannot retry a completed job.")

    before = dict(job)
    history = list(job.get("retry_history") or [])
    history.append(
        {
            "reason": cleaned,
            "requested_by": actor_id,
            "requested_at": _now_iso(),
            "prior_state": job.get("state"),
        }
    )
    job["retry_history"] = history
    job["state"] = "queued"
    job["last_error"] = None
    transmission_store.save_job(job)

    audit_logger.append_event(
        actor_id=actor_id,
        action="TRANSMISSION_RETRY_REQUESTED",
        before=before,
        after=job,
        meta={"job_id": job_id, "reason": cleaned},
    )
    return job
