"""Scheduler/worker to update statutory deadlines."""

from __future__ import annotations

from datetime import datetime, timezone
import math
import os
from typing import Any, Dict, Iterable, Optional

from engine import counter_deadlines, deadline_store, notifications


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def _warn_days_from_env(default: int = 3) -> int:
    raw = os.getenv("COUNTER_DEADLINE_WARN_DAYS")
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed >= 0 else default


def _parse_iso8601(value: str) -> Optional[datetime]:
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


def _resolve_channels(raw: Optional[Iterable[str]]) -> Iterable[str]:
    if raw is None:
        return notifications.parse_channels(os.getenv("COUNTER_DEADLINE_NOTIFY_CHANNELS"))
    return [str(item).strip().lower() for item in raw if str(item).strip()]


def process_deadlines(
    *,
    now_iso: Optional[str] = None,
    warn_days: Optional[int] = None,
    actor_id: str = "system",
    base_dir: str = "data",
    channels: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    if not counter_deadlines.counter_workflow_enabled():
        return {"ok": False, "skipped": "COUNTER_WORKFLOW_ENABLED=false"}

    now = _parse_iso8601(now_iso or "") or datetime.now(timezone.utc)
    warn_threshold = warn_days if warn_days is not None else _warn_days_from_env()
    notify_channels = list(_resolve_channels(channels))

    warned = 0
    missed = 0
    checked = 0

    for record in deadline_store.list_deadlines(base_dir=base_dir):
        if record.get("deadline_type") != counter_deadlines.DEFAULT_DEADLINE_TYPE:
            continue
        status = str(record.get("status") or "open")
        if status in {"missed", "met"}:
            continue
        due_at = _parse_iso8601(str(record.get("due_at") or ""))
        if not due_at:
            continue

        checked += 1
        delta = due_at - now
        remaining_days = math.ceil(delta.total_seconds() / 86400)

        if delta.total_seconds() < 0 and status != "missed":
            updated = deadline_store.update_deadline_status(
                str(record.get("deadline_id") or ""),
                "missed",
                actor_id,
                base_dir=base_dir,
                meta={"days_remaining": remaining_days},
            )
            notifications.notify_deadline(
                deadline=updated,
                event_type="deadline_missed",
                actor_id=actor_id,
                channels=notify_channels,
                base_dir=base_dir,
            )
            missed += 1
            continue

        if status == "open" and delta.total_seconds() >= 0 and remaining_days <= warn_threshold:
            updated = deadline_store.update_deadline_status(
                str(record.get("deadline_id") or ""),
                "warned",
                actor_id,
                base_dir=base_dir,
                meta={"days_remaining": remaining_days},
            )
            notifications.notify_deadline(
                deadline=updated,
                event_type="deadline_warned",
                actor_id=actor_id,
                channels=notify_channels,
                base_dir=base_dir,
            )
            warned += 1

    return {
        "ok": True,
        "checked": checked,
        "warned": warned,
        "missed": missed,
        "warn_days": warn_threshold,
        "notifications": notify_channels,
    }
