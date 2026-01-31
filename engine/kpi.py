"""Read-only KPI calculations for ops reporting."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from engine.ops_index import OpsIndex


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


def _mean(values: List[float]) -> float:
    if not values:
        return 0.0
    return float(sum(values) / len(values))


def _notice_provider_id(notice: Dict[str, Any]) -> str:
    routing = notice.get("provider_routing") or {}
    override = routing.get("override") or {}
    return str(
        routing.get("provider_id")
        or override.get("selected_provider_id")
        or ""
    )


def compute_kpis(ops_index: OpsIndex) -> Dict[str, Any]:
    draft_to_approved: List[float] = []
    approved_to_sent: List[float] = []

    for notice_id, lifecycle in ops_index.lifecycle.items():
        drafted_at = _parse_iso8601(str(lifecycle.get("drafted_at") or ""))
        approved_at = _parse_iso8601(str(lifecycle.get("approved_at") or ""))
        sent_at = _parse_iso8601(str(lifecycle.get("sent_at") or ""))

        if drafted_at and approved_at:
            draft_to_approved.append((approved_at - drafted_at).total_seconds())
        if approved_at and sent_at:
            approved_to_sent.append((sent_at - approved_at).total_seconds())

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

    receipt_lags: List[float] = []
    for job_id, created_at in job_created.items():
        completed_at = job_completed.get(job_id)
        if completed_at:
            receipt_lags.append((completed_at - created_at).total_seconds())

    counts_by_provider: Dict[str, int] = {}
    for notice in ops_index.notices.values():
        provider_id = _notice_provider_id(notice)
        if not provider_id:
            continue
        counts_by_provider[provider_id] = counts_by_provider.get(provider_id, 0) + 1

    counts_by_method: Dict[str, int] = {}
    for job in ops_index.transmissions.values():
        method = str(job.get("method") or "")
        if not method:
            continue
        counts_by_method[method] = counts_by_method.get(method, 0) + 1

    rejection_counts: Dict[str, int] = {}
    for event in ops_index.audit_events:
        if event.get("action") != "NOTICE_REJECTED":
            continue
        reason_code = str((event.get("meta") or {}).get("reason_code") or "")
        if not reason_code:
            continue
        rejection_counts[reason_code] = rejection_counts.get(reason_code, 0) + 1

    ambiguous_total = 0
    overrides = 0
    for notice in ops_index.notices.values():
        routing = notice.get("provider_routing") or {}
        if routing.get("resolution_status") == "provider_ambiguous":
            ambiguous_total += 1
            override = routing.get("override") or {}
            if str(override.get("reason", "")).strip():
                overrides += 1
    override_rate = float(overrides / ambiguous_total) if ambiguous_total else 0.0

    counter_stats = {
        "total": 0,
        "incomplete": 0,
        "escalated": 0,
        "restored": 0,
        "litigated": 0,
    }
    for counter in ops_index.counter_notices.values():
        counter_stats["total"] += 1
        state = counter.get("state")
        if state == "incomplete":
            counter_stats["incomplete"] += 1
        if state in {"litigation_hold", "request_more_info"}:
            counter_stats["escalated"] += 1
        if state == "allow_restoration":
            counter_stats["restored"] += 1
        if state in {"litigated", "litigation_hold"}:
            counter_stats["litigated"] += 1

    return {
        "notice_cycle_time_seconds": {
            "draft_to_approved_avg": _mean(draft_to_approved),
            "draft_to_approved_count": len(draft_to_approved),
            "approved_to_sent_avg": _mean(approved_to_sent),
            "approved_to_sent_count": len(approved_to_sent),
        },
        "receipt_lag_seconds": {
            "avg": _mean(receipt_lags),
            "count": len(receipt_lags),
        },
        "counts_by_provider_id": counts_by_provider,
        "counts_by_transmission_method": counts_by_method,
        "rejection_counts_by_reason_code": rejection_counts,
        "override_rate": override_rate,
        "counter_notice_stats": counter_stats,
    }
