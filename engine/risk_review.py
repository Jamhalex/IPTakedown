"""Risk review analytics for ops oversight (read-only)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

from engine.ops_index import OpsIndex


OVERRIDE_MIN_COUNT = 3
OVERRIDE_RATE_THRESHOLD = 0.5
REJECTION_REPEAT_THRESHOLD = 3
RECEIPT_LAG_THRESHOLD_DAYS = 7
RATE_LIMIT_BLOCK_THRESHOLD = 3
NOTICE_STUCK_DAYS = 14
APPROVED_STUCK_DAYS = 7
JOB_STUCK_DAYS = 3
COUNTER_DECISION_STUCK_DAYS = 14


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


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


def _notice_age_days(notice: Dict[str, Any], now: datetime) -> Tuple[float, str | None]:
    timestamps = [
        notice.get("updated_at"),
        notice.get("official_at"),
    ]
    signature = notice.get("signature") or {}
    timestamps.append(signature.get("signed_at"))
    for value in timestamps:
        parsed = _parse_iso8601(str(value or ""))
        if parsed:
            return (now - parsed).total_seconds() / 86400, str(value)
    return (0.0, None)


def _job_age_days(job: Dict[str, Any], now: datetime) -> Tuple[float, str | None]:
    created_at = job.get("created_at")
    parsed = _parse_iso8601(str(created_at or ""))
    if parsed:
        return (now - parsed).total_seconds() / 86400, str(created_at)
    return (0.0, None)


def _counter_age_days(counter: Dict[str, Any], now: datetime) -> Tuple[float, str | None]:
    for value in (counter.get("updated_at"), counter.get("received_at"), counter.get("created_at")):
        parsed = _parse_iso8601(str(value or ""))
        if parsed:
            return (now - parsed).total_seconds() / 86400, str(value)
    return (0.0, None)


def analyze_risks(ops_index: OpsIndex) -> Dict[str, Any]:
    now = _now_utc()
    risks: List[Dict[str, Any]] = []

    overrides_by_provider: Dict[str, Dict[str, int]] = {}
    for notice in ops_index.notices.values():
        routing = notice.get("provider_routing") or {}
        if routing.get("resolution_status") != "provider_ambiguous":
            continue
        provider_id = _notice_provider_id(notice) or "unknown"
        entry = overrides_by_provider.setdefault(provider_id, {"ambiguous": 0, "override": 0})
        entry["ambiguous"] += 1
        override = routing.get("override") or {}
        if str(override.get("reason", "")).strip():
            entry["override"] += 1

    for provider_id, counts in overrides_by_provider.items():
        ambiguous = counts["ambiguous"]
        overrides = counts["override"]
        if ambiguous >= OVERRIDE_MIN_COUNT and ambiguous > 0:
            rate = overrides / ambiguous
            if rate >= OVERRIDE_RATE_THRESHOLD:
                risks.append(
                    {
                        "risk_type": "high_override_frequency",
                        "affected_ids": [provider_id],
                        "evidence_refs": [f"provider:{provider_id}"],
                        "suggested_human_action": "Review provider resolution rules and training.",
                    }
                )

    rejection_counts: Dict[str, int] = {}
    rejection_refs: Dict[str, List[str]] = {}
    for event in ops_index.audit_events:
        if event.get("action") != "NOTICE_REJECTED":
            continue
        reason_code = str((event.get("meta") or {}).get("reason_code") or "")
        if not reason_code:
            continue
        rejection_counts[reason_code] = rejection_counts.get(reason_code, 0) + 1
        notice_id = (event.get("after") or {}).get("notice_id")
        if notice_id:
            rejection_refs.setdefault(reason_code, []).append(f"notice:{notice_id}")

    for reason_code, count in rejection_counts.items():
        if count >= REJECTION_REPEAT_THRESHOLD:
            risks.append(
                {
                    "risk_type": "repeated_rejection_reason",
                    "affected_ids": [reason_code],
                    "evidence_refs": rejection_refs.get(reason_code, []),
                    "suggested_human_action": "Review intake quality and rejection guidance.",
                }
            )

    job_created: Dict[str, datetime] = {}
    job_completed: Dict[str, datetime] = {}
    for event in ops_index.audit_events:
        action = event.get("action")
        timestamp = _parse_iso8601(str(event.get("timestamp") or ""))
        if not timestamp:
            continue
        if action == "TRANSMISSION_JOB_CREATED":
            job_id = str((event.get("after") or {}).get("job_id") or "")
            if job_id:
                job_created[job_id] = timestamp
        if action == "TRANSMISSION_COMPLETED":
            job_id = str((event.get("after") or {}).get("job_id") or "")
            if job_id:
                job_completed[job_id] = timestamp

    lag_threshold = timedelta(days=RECEIPT_LAG_THRESHOLD_DAYS)
    lagged_jobs: List[str] = []
    for job_id, created_at in job_created.items():
        completed_at = job_completed.get(job_id)
        if completed_at and completed_at - created_at > lag_threshold:
            lagged_jobs.append(job_id)
    if lagged_jobs:
        risks.append(
            {
                "risk_type": "receipt_lag_outlier",
                "affected_ids": sorted(lagged_jobs),
                "evidence_refs": [f"job:{job_id}" for job_id in lagged_jobs],
                "suggested_human_action": "Review receipt capture workflow delays.",
            }
        )

    block_threshold = now - timedelta(days=7)
    blocks_by_provider: Dict[str, int] = {}
    for event in ops_index.audit_events:
        if event.get("action") != "RATE_LIMIT_BLOCKED":
            continue
        timestamp = _parse_iso8601(str(event.get("timestamp") or ""))
        if not timestamp or timestamp < block_threshold:
            continue
        provider_id = str((event.get("meta") or {}).get("provider_id") or "unknown")
        blocks_by_provider[provider_id] = blocks_by_provider.get(provider_id, 0) + 1
    for provider_id, count in blocks_by_provider.items():
        if count >= RATE_LIMIT_BLOCK_THRESHOLD:
            risks.append(
                {
                    "risk_type": "frequent_rate_limit_blocks",
                    "affected_ids": [provider_id],
                    "evidence_refs": [f"provider:{provider_id}"],
                    "suggested_human_action": "Adjust scheduling or rate limits.",
                }
            )

    stuck_notice_ids: List[str] = []
    stuck_approved_ids: List[str] = []
    for notice_id, notice in ops_index.notices.items():
        state = notice.get("state")
        age_days, _ = _notice_age_days(notice, now)
        if state == "in_review" and age_days >= NOTICE_STUCK_DAYS:
            stuck_notice_ids.append(notice_id)
        if state == "approved" and age_days >= APPROVED_STUCK_DAYS:
            stuck_approved_ids.append(notice_id)

    if stuck_notice_ids:
        risks.append(
            {
                "risk_type": "stuck_in_review",
                "affected_ids": sorted(stuck_notice_ids),
                "evidence_refs": [f"notice:{notice_id}" for notice_id in stuck_notice_ids],
                "suggested_human_action": "Escalate for attorney review completion.",
            }
        )

    if stuck_approved_ids:
        risks.append(
            {
                "risk_type": "stuck_approved_no_send",
                "affected_ids": sorted(stuck_approved_ids),
                "evidence_refs": [f"notice:{notice_id}" for notice_id in stuck_approved_ids],
                "suggested_human_action": "Queue manual transmission.",
            }
        )

    stuck_jobs: List[str] = []
    for job_id, job in ops_index.transmissions.items():
        if job.get("state") not in {"ready_for_manual", "sent_pending_receipt"}:
            continue
        age_days, _ = _job_age_days(job, now)
        if age_days >= JOB_STUCK_DAYS:
            stuck_jobs.append(job_id)
    if stuck_jobs:
        risks.append(
            {
                "risk_type": "stuck_transmission_jobs",
                "affected_ids": sorted(stuck_jobs),
                "evidence_refs": [f"job:{job_id}" for job_id in stuck_jobs],
                "suggested_human_action": "Follow up on manual send status.",
            }
        )

    stuck_counters: List[str] = []
    for counter_id, counter in ops_index.counter_notices.items():
        if counter.get("state") != "awaiting_attorney_decision":
            continue
        age_days, _ = _counter_age_days(counter, now)
        if age_days >= COUNTER_DECISION_STUCK_DAYS:
            stuck_counters.append(counter_id)
    if stuck_counters:
        risks.append(
            {
                "risk_type": "stuck_counter_decision",
                "affected_ids": sorted(stuck_counters),
                "evidence_refs": [f"counter:{counter_id}" for counter_id in stuck_counters],
                "suggested_human_action": "Escalate counter-notice decision.",
            }
        )

    return {"generated_at": now.isoformat(), "risks": risks}
