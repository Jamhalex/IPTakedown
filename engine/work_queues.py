"""Work queue builders for ops dashboard."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from engine.ops_index import OpsIndex
from engine import evidence_engine, matching


def _parse_iso8601(value: str) -> datetime | None:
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


def _notice_provider_id(notice: Dict[str, Any]) -> str:
    routing = notice.get("provider_routing") or {}
    override = routing.get("override") or {}
    return str(
        routing.get("provider_id")
        or override.get("selected_provider_id")
        or ""
    )


def _notice_created_at(ops_index: OpsIndex, notice_id: str, notice: Dict[str, Any]) -> str:
    lifecycle = ops_index.lifecycle.get(notice_id) or {}
    for field in ("drafted_at", "approved_at", "sent_at"):
        if lifecycle.get(field):
            return str(lifecycle.get(field))
    for field in ("official_at", "created_at", "updated_at"):
        if notice.get(field):
            return str(notice.get(field))
    signature = notice.get("signature") or {}
    if signature.get("signed_at"):
        return str(signature.get("signed_at"))
    return ""


def _counter_created_at(counter: Dict[str, Any]) -> str:
    for field in ("created_at", "received_at", "updated_at"):
        if counter.get(field):
            return str(counter.get(field))
    return ""


def _ready_for_signature(notice: Dict[str, Any]) -> bool:
    if notice.get("ready_for_signature") is True:
        return True
    readiness = notice.get("readiness") or {}
    if readiness.get("ready_for_signature") is True:
        return True
    review_packet = notice.get("review_packet") or {}
    readiness = review_packet.get("readiness") or {}
    return readiness.get("ready_for_signature") is True


def _queue_item(
    primary_id: str,
    notice_id: str,
    provider_id: str,
    state: str,
    created_at: str,
    next_action: str,
) -> Dict[str, Any]:
    return {
        "primary_id": primary_id,
        "notice_id": notice_id or None,
        "provider_id": provider_id or None,
        "state": state or None,
        "created_at": created_at or None,
        "recommended_next_action": next_action,
    }


def _deadline_within(
    now: datetime, deadline: str, threshold_days: int
) -> bool:
    parsed = _parse_iso8601(deadline)
    if parsed is None:
        return False
    delta = parsed - now
    if delta.total_seconds() < 0:
        return False
    return delta <= timedelta(days=threshold_days)


def build_work_queues(
    ops_index: OpsIndex,
    now_iso8601: str,
    soon_days: List[int] | None = None,
) -> Dict[str, List[Dict[str, Any]]]:
    soon_days = sorted({int(day) for day in (soon_days or [1, 3, 7])})
    now = _parse_iso8601(now_iso8601) or datetime.now(timezone.utc)
    deadline_threshold = max(soon_days) if soon_days else 0

    queues: Dict[str, List[Dict[str, Any]]] = {
        "ATTORNEY_REVIEW": [],
        "SIGN_REQUIRED": [],
        "PROMOTE_REQUIRED": [],
        "APPROVAL_REQUIRED": [],
        "READY_TO_SEND": [],
        "AWAITING_RECEIPT": [],
        "SEND_REVIEW": [],
        "SENT": [],
        "FAILED_JOBS": [],
        "COUNTER_INCOMPLETE": [],
        "COUNTER_AWAITING_DECISION": [],
        "DEADLINE_SOON": [],
        "RATE_LIMIT_BLOCKED_RECENT": [],
        "DISCOVERY_REVIEW": [],
        "HUNTER_REVIEW": [],
        "MATCH_REVIEW": [],
        "EVIDENCE_LOCK": [],
    }

    for notice_id, notice in ops_index.notices.items():
        state = notice.get("state")
        provider_id = _notice_provider_id(notice)
        created_at = _notice_created_at(ops_index, notice_id, notice)

        if state == "in_review":
            queues["ATTORNEY_REVIEW"].append(
                _queue_item(
                    notice_id,
                    notice_id,
                    provider_id,
                    state,
                    created_at,
                    "Complete legal review",
                )
            )
            if _ready_for_signature(notice):
                queues["SIGN_REQUIRED"].append(
                    _queue_item(
                        notice_id,
                        notice_id,
                        provider_id,
                        state,
                        created_at,
                        "Collect signature",
                    )
                )
        if state == "signed":
            queues["PROMOTE_REQUIRED"].append(
                _queue_item(
                    notice_id,
                    notice_id,
                    provider_id,
                    state,
                    created_at,
                    "Promote notice to official",
                )
            )
        if state == "official":
            queues["APPROVAL_REQUIRED"].append(
                _queue_item(
                    notice_id,
                    notice_id,
                    provider_id,
                    state,
                    created_at,
                    "Approve notice",
                )
            )
        if state == "approved":
            if (
                notice_id not in ops_index.notice_to_transmissions
                and notice_id not in ops_index.notice_to_sends
            ):
                queues["READY_TO_SEND"].append(
                    _queue_item(
                        notice_id,
                        notice_id,
                        provider_id,
                        state,
                        created_at,
                        "Queue manual transmission",
                    )
                )

    for job_id, job in ops_index.transmissions.items():
        state = job.get("state")
        notice_id = str(job.get("notice_id") or "")
        provider_id = str(job.get("provider_id") or "")
        created_at = str(job.get("created_at") or "")

        if state in {"ready_for_manual", "sent_pending_receipt"}:
            queues["AWAITING_RECEIPT"].append(
                _queue_item(
                    job_id,
                    notice_id,
                    provider_id,
                    state,
                    created_at,
                    "Attach receipt evidence",
                )
            )
        if state == "failed":
            queues["FAILED_JOBS"].append(
                _queue_item(
                    job_id,
                    notice_id,
                    provider_id,
                    state,
                    created_at,
                    "Review failure and plan retry",
                )
            )

    for send_id, intent in ops_index.send_intents.items():
        status = intent.get("status")
        notice_id = str(intent.get("notice_id") or "")
        provider_id = str(intent.get("provider_id") or "")
        created_at = str(intent.get("created_at") or "")

        if status == "queued":
            queues["SEND_REVIEW"].append(
                _queue_item(
                    send_id,
                    notice_id,
                    provider_id,
                    str(status),
                    created_at,
                    "Transmit manually and confirm receipt",
                )
            )
        if status == "confirmed":
            queues["SENT"].append(
                _queue_item(
                    send_id,
                    notice_id,
                    provider_id,
                    str(status),
                    created_at,
                    "Receipt confirmed",
                )
            )

    for counter_id, counter in ops_index.counter_notices.items():
        state = counter.get("state")
        provider_id = str(counter.get("provider_id") or "")
        created_at = _counter_created_at(counter)

        if state == "incomplete":
            queues["COUNTER_INCOMPLETE"].append(
                _queue_item(
                    counter_id,
                    str(counter.get("original_notice_id") or ""),
                    provider_id,
                    state,
                    created_at,
                    "Collect missing counter-notice fields",
                )
            )
        if state == "awaiting_attorney_decision":
            queues["COUNTER_AWAITING_DECISION"].append(
                _queue_item(
                    counter_id,
                    str(counter.get("original_notice_id") or ""),
                    provider_id,
                    state,
                    created_at,
                    "Attorney decision required",
                )
            )

        restoration = counter.get("restoration_window") or {}
        earliest_at = restoration.get("earliest_at")
        latest_at = restoration.get("latest_at")
        within_earliest = (
            earliest_at and _deadline_within(now, str(earliest_at), deadline_threshold)
        )
        within_latest = (
            latest_at and _deadline_within(now, str(latest_at), deadline_threshold)
        )
        if within_earliest or within_latest:
            queues["DEADLINE_SOON"].append(
                _queue_item(
                    counter_id,
                    str(counter.get("original_notice_id") or ""),
                    provider_id,
                    state,
                    created_at,
                    "Review restoration deadline",
                )
            )

    for idx, event in enumerate(ops_index.audit_events):
        if event.get("action") != "RATE_LIMIT_BLOCKED":
            continue
        timestamp = str(event.get("timestamp") or "")
        parsed = _parse_iso8601(timestamp)
        if not parsed:
            continue
        if now - parsed > timedelta(hours=24):
            continue
        meta = event.get("meta") or {}
        provider_id = str(meta.get("provider_id") or "")
        queues["RATE_LIMIT_BLOCKED_RECENT"].append(
            _queue_item(
                f"rate_limit:{idx}",
                str(meta.get("notice_id") or ""),
                provider_id,
                "blocked",
                timestamp,
                "Review rate limit before sending",
            )
        )

    for item_id, item in ops_index.discovery_items.items():
        status = item.get("status")
        metadata = item.get("metadata") or {}
        if metadata.get("web_hunter"):
            continue
        if status not in {"discovered", "in_review"}:
            continue
        created_at = str(item.get("reviewed_at") or item.get("discovered_at") or "")
        queue_item = _queue_item(
            item_id,
            "",
            "",
            str(status or ""),
            created_at,
            "Attorney review candidate; link to match/evidence",
        )
        queue_item["domain"] = item.get("domain")
        queue_item["url"] = item.get("url")
        queues["DISCOVERY_REVIEW"].append(queue_item)

    for item_id, item in ops_index.discovery_items.items():
        metadata = item.get("metadata") or {}
        hunter_meta = metadata.get("web_hunter") or {}
        if not hunter_meta:
            continue
        status = item.get("status")
        if status != "discovered":
            continue
        queue_item = _queue_item(
            item_id,
            str(hunter_meta.get("job_id") or ""),
            "",
            str(status or ""),
            str(item.get("discovered_at") or ""),
            "Review hunter-discovered candidate before matching",
        )
        queue_item["domain"] = item.get("domain")
        queue_item["url"] = item.get("url")
        queue_item["job_id"] = hunter_meta.get("job_id")
        queue_item["seed_url"] = hunter_meta.get("seed_url")
        queues["HUNTER_REVIEW"].append(queue_item)

    for pair_id, result in ops_index.matching_results.items():
        score = result.get("score")
        status = result.get("status")
        if status != "computed":
            continue
        if not isinstance(score, (int, float)):
            continue
        if float(score) < matching.HIGH_CONFIDENCE_THRESHOLD:
            continue
        created_at = str(result.get("created_at") or "")
        queue_item = _queue_item(
            pair_id,
            str(result.get("work_id") or ""),
            "",
            str(status or ""),
            created_at,
            "Attorney review match signals; decide evidence/notice path",
        )
        queue_item["item_id"] = result.get("item_id")
        queue_item["score"] = score
        queues["MATCH_REVIEW"].append(queue_item)

    for notice_id, notice in ops_index.notices.items():
        evidence = notice.get("evidence_package") or {}
        evidence_ids = evidence_engine.extract_evidence_ids(evidence)
        if not evidence_ids:
            continue
        provider_id = _notice_provider_id(notice)
        created_at = _notice_created_at(ops_index, notice_id, notice)
        for evidence_id in evidence_ids:
            record = ops_index.evidence_records.get(evidence_id)
            if record and record.get("locked") is True:
                continue
            queue_item = _queue_item(
                f"{notice_id}:{evidence_id}",
                notice_id,
                provider_id,
                "unlocked",
                created_at,
                "Lock evidence before approval/sending",
            )
            queue_item["evidence_id"] = evidence_id
            queues["EVIDENCE_LOCK"].append(queue_item)

    for key, items in queues.items():
        items.sort(key=lambda item: (item.get("created_at") or "", item.get("primary_id") or ""))
        queues[key] = items

    return queues
