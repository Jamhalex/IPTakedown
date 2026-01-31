"""Manual-first outbox generation for approved notices."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
import uuid

from engine import audit_logger, evidence_engine, notice_builder, notice_store, payload_builder, provider_registry
from engine import rights_registry
from engine import transmission_store
from engine.transmission import TransmissionJob


ALLOWED_METHODS = {"email", "web_form"}
PREVIEW_STATES = {"draft", "in_review", "signed", "official", "approved"}


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _outbox_root() -> Path:
    path = _root_dir() / "outbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _preview_root() -> Path:
    path = _outbox_root() / "previews"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat()


def _timestamp_slug() -> str:
    return _now_utc().strftime("%Y%m%dT%H%M%SZ")


def _rate_limit_key(provider_id: str, method: str) -> str:
    return f"{provider_id}:{method}"


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _write_text(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8") as handle:
        handle.write(content)


def _format_rfc822_date(value: datetime) -> str:
    return format_datetime(value)


def _payload_parts(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("parts"), list):
        return list(payload["parts"])
    return [payload]


def _write_eml(path: Path, payload: Dict[str, Any], now: datetime) -> None:
    from_addr = str(payload.get("from") or "")
    to_addr = str(payload.get("to") or "")
    subject = str(payload.get("subject") or "")
    body = str(payload.get("body") or "")
    lines = [
        f"From: {from_addr}",
        f"To: {to_addr}",
        f"Subject: {subject}",
        f"Date: {_format_rfc822_date(now)}",
        "",
        body,
    ]
    _write_text(path, "\n".join(lines))


def _write_email_drafts(outbox_dir: Path, payload: Dict[str, Any]) -> List[str]:
    drafts: List[str] = []
    now = _now_utc()
    for idx, part in enumerate(_payload_parts(payload), start=1):
        filename = "notice.eml" if idx == 1 else f"notice_part{idx}.eml"
        _write_eml(outbox_dir / filename, part, now)
        drafts.append(str(outbox_dir / filename))
    return drafts


def _provider_form_url(provider: Dict[str, Any]) -> str:
    for key in ("web_form_url", "form_url", "submission_url", "contact_url"):
        value = provider.get(key)
        if value:
            return str(value)
    return ""


def _build_email_instructions(payload: Dict[str, Any], draft_paths: List[str]) -> str:
    attachments = []
    for part in _payload_parts(payload):
        attachments.extend(list(part.get("attachments") or []))
    attachment_note = "None" if not attachments else ", ".join(str(item) for item in attachments)

    lines = [
        "Manual Email Transmission Plan",
        "",
        "Steps:",
        "1) Open the draft .eml file(s) in your email client.",
        "2) Confirm To/Subject/Body match provider_payload.json.",
        "3) Attach files listed in provider_payload.json if required.",
        "4) Send manually and capture the Message-ID or confirmation.",
        "",
        "Drafts:",
    ]
    lines.extend(f"- {Path(path).name}" for path in draft_paths)
    lines.extend(["", f"Attachments: {attachment_note}"])
    return "\n".join(lines)


def _build_form_instructions(payload: Dict[str, Any], form_url: str) -> str:
    parts = _payload_parts(payload)
    field_names = sorted({field for part in parts for field in part.keys()})
    lines = [
        "Manual Web Form Transmission Plan",
        "",
        f"Form URL: {form_url or 'UNKNOWN'}",
        "",
        "Steps:",
        "1) Open the provider form URL in a browser.",
        "2) Copy fields from form_fields.json into the form.",
        "3) Submit manually and capture the confirmation reference.",
        "",
        "Fields:",
    ]
    lines.extend(f"- {field}" for field in field_names)
    if len(parts) > 1:
        lines.append("")
        lines.append(f"Multiple submissions required: {len(parts)} parts.")
    return "\n".join(lines)


def _assert_notice_ready_for_transmission(notice: Dict[str, Any]) -> None:
    if notice.get("state") != "approved":
        raise ValueError("Notice must be approved before transmission.")
    evidence_state = (notice.get("evidence_package") or {}).get("state")
    if evidence_state != "locked":
        raise ValueError("Evidence must be locked before transmission.")
    evidence_ids = evidence_engine.extract_evidence_ids(notice.get("evidence_package") or {})
    if evidence_ids and not evidence_engine.verify_locked(evidence_ids):
        raise ValueError("Evidence must be locked in evidence engine before transmission.")
    authority_check = rights_registry.validate_authority_reference(
        str(notice.get("authority_id") or ""),
        str(notice.get("client_id") or ""),
        str(notice.get("work_id") or ""),
        "takedown",
    )
    if authority_check.get("status") != "PASS":
        raise ValueError(f"Authority validation failed: {authority_check.get('reason')}")
    notice_builder._validate_override_for_submission(notice.get("provider_routing") or {})
    if not (notice.get("provider_routing") or {}).get("provider_id"):
        raise ValueError("provider_id is required in provider_routing.")


def _load_audit_events() -> List[Dict[str, Any]]:
    log_path = audit_logger._audit_log_path()
    if not log_path.exists():
        return []
    events: List[Dict[str, Any]] = []
    with log_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


def _parse_timestamp(value: str) -> datetime | None:
    if not value:
        return None
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(candidate)
    except ValueError:
        return None


def _count_recent_jobs(
    provider_id: str, method: str, window: timedelta, now: datetime
) -> int:
    window_start = now - window
    count = 0
    for event in _load_audit_events():
        if event.get("action") != "TRANSMISSION_JOB_CREATED":
            continue
        meta = event.get("meta") or {}
        if meta.get("provider_id") != provider_id or meta.get("method") != method:
            continue
        timestamp = _parse_timestamp(str(event.get("timestamp", "")))
        if timestamp is None:
            continue
        if window_start <= timestamp <= now:
            count += 1
    return count


def _check_rate_limits(provider: Dict[str, Any], method: str, actor_id: str) -> None:
    constraints = provider.get("constraints") or {}
    rate_limit = constraints.get("rate_limit") or {}
    max_per_day = rate_limit.get("max_per_day")
    max_per_hour = rate_limit.get("max_per_hour")
    provider_id = str(provider.get("provider_id") or "")
    now = _now_utc()

    if isinstance(max_per_hour, int) and max_per_hour > 0:
        count = _count_recent_jobs(provider_id, method, timedelta(hours=1), now)
        if count >= max_per_hour:
            audit_logger.append_event(
                actor_id=actor_id,
                action="RATE_LIMIT_BLOCKED",
                before={},
                after={"provider_id": provider_id, "method": method},
                meta={
                    "provider_id": provider_id,
                    "method": method,
                    "max_per_hour": max_per_hour,
                    "window": "hour",
                    "count": count,
                },
            )
            raise ValueError("Rate limit exceeded for provider/hour.")

    if isinstance(max_per_day, int) and max_per_day > 0:
        count = _count_recent_jobs(provider_id, method, timedelta(days=1), now)
        if count >= max_per_day:
            audit_logger.append_event(
                actor_id=actor_id,
                action="RATE_LIMIT_BLOCKED",
                before={},
                after={"provider_id": provider_id, "method": method},
                meta={
                    "provider_id": provider_id,
                    "method": method,
                    "max_per_day": max_per_day,
                    "window": "day",
                    "count": count,
                },
            )
            raise ValueError("Rate limit exceeded for provider/day.")


def queue_transmission(notice_id: str, method: str, actor_id: str) -> Tuple[str, str]:
    if method not in ALLOWED_METHODS:
        raise ValueError("method must be email or web_form.")

    notice = notice_store.load_notice(notice_id)
    _assert_notice_ready_for_transmission(notice)

    provider_id = (notice.get("provider_routing") or {}).get("provider_id")
    provider = provider_registry.load_provider(provider_id)
    _check_rate_limits(provider, method, actor_id)

    context = payload_builder.build_payload_context(notice_id, method, preview=False)
    adapter_result = context["adapter_result"]
    packet = context["review_packet"]

    job_id = str(uuid.uuid4())
    outbox_dir = _outbox_root() / job_id
    outbox_dir.mkdir(parents=True, exist_ok=True)

    provider_payload_path = outbox_dir / "provider_payload.json"
    review_packet_path = outbox_dir / "review_packet.json"
    instructions_path = outbox_dir / "instructions.txt"

    _write_json(provider_payload_path, adapter_result.payload)
    _write_json(review_packet_path, packet)

    outbox_paths: Dict[str, Any] = {
        "root": str(outbox_dir),
        "provider_payload": str(provider_payload_path),
        "review_packet": str(review_packet_path),
        "instructions": str(instructions_path),
    }

    if method == "email":
        draft_paths = _write_email_drafts(outbox_dir, adapter_result.payload)
        instructions = _build_email_instructions(adapter_result.payload, draft_paths)
        outbox_paths["email_drafts"] = list(draft_paths)
    else:
        form_url = _provider_form_url(provider)
        form_fields_path = outbox_dir / "form_fields.json"
        _write_json(form_fields_path, {"form_url": form_url, "fields": adapter_result.payload})
        instructions = _build_form_instructions(adapter_result.payload, form_url)
        outbox_paths["form_fields"] = str(form_fields_path)

    _write_text(instructions_path, instructions)

    send_plan = {
        "method": method,
        "provider_id": provider_id,
        "adapter_id": adapter_result.adapter_id,
        "payload": adapter_result.payload,
        "review_packet": packet,
        "instructions": instructions,
        "outbox_paths": outbox_paths,
    }

    job = TransmissionJob(
        job_id=job_id,
        notice_id=notice_id,
        provider_id=provider_id,
        method=method,
        adapter_id=adapter_result.adapter_id,
        state="ready_for_manual",
        created_by=actor_id,
        created_at=_now_iso(),
        send_plan=send_plan,
        receipt=None,
        retry_history=[],
        rate_limit_key=_rate_limit_key(provider_id, method),
        last_error=None,
    )

    transmission_store.save_job(job)

    audit_logger.append_event(
        actor_id=actor_id,
        action="OUTBOX_CREATED",
        before={},
        after={"job_id": job_id, "notice_id": notice_id},
        meta={"outbox_path": str(outbox_dir), "method": method},
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="TRANSMISSION_JOB_CREATED",
        before={},
        after={"job_id": job_id, "notice_id": notice_id},
        meta={
            "provider_id": provider_id,
            "method": method,
            "rate_limit_key": _rate_limit_key(provider_id, method),
        },
    )

    return job_id, str(outbox_dir)


def preview_outbox(notice_id: str, method: str, actor_id: str) -> str:
    if method not in ALLOWED_METHODS:
        raise ValueError("method must be email or web_form.")
    notice = notice_store.load_notice(notice_id)
    if notice.get("state") not in PREVIEW_STATES:
        raise ValueError("Notice state not allowed for preview outbox.")
    if not (notice.get("provider_routing") or {}).get("provider_id"):
        raise ValueError("provider_id is required in provider_routing.")

    context = payload_builder.build_payload_context(notice_id, method, preview=True)
    adapter_result = context["adapter_result"]
    packet = context["review_packet"]

    outbox_dir = _preview_root() / notice_id / _timestamp_slug()
    outbox_dir.mkdir(parents=True, exist_ok=True)

    provider_payload_path = outbox_dir / "provider_payload.json"
    review_packet_path = outbox_dir / "review_packet.json"
    instructions_path = outbox_dir / "instructions.txt"

    _write_json(provider_payload_path, adapter_result.payload)
    _write_json(review_packet_path, packet)

    if method == "email":
        draft_paths = _write_email_drafts(outbox_dir, adapter_result.payload)
        instructions = _build_email_instructions(adapter_result.payload, draft_paths)
    else:
        provider = provider_registry.load_provider(
            (notice.get("provider_routing") or {}).get("provider_id")
        )
        form_url = _provider_form_url(provider)
        form_fields_path = outbox_dir / "form_fields.json"
        _write_json(form_fields_path, {"form_url": form_url, "fields": adapter_result.payload})
        instructions = _build_form_instructions(adapter_result.payload, form_url)

    _write_text(instructions_path, instructions)

    audit_logger.append_event(
        actor_id=actor_id,
        action="OUTBOX_PREVIEWED",
        before={},
        after={"notice_id": notice_id, "method": method},
        meta={"outbox_path": str(outbox_dir)},
    )

    return str(outbox_dir)
