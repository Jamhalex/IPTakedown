"""Notification helpers (log/email/slack placeholders)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _notifications_path(base_dir: str = "data") -> Path:
    if base_dir == "data":
        path = _root_dir() / "data" / "notifications.log"
    else:
        path = Path(base_dir) / "notifications.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_channels(raw: Optional[str]) -> List[str]:
    if not raw:
        return ["log"]
    channels = [entry.strip().lower() for entry in raw.split(",") if entry.strip()]
    return channels or ["log"]


def _append(record: Dict[str, Any], base_dir: str = "data") -> None:
    path = _notifications_path(base_dir)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


def notify_deadline(
    *,
    deadline: Dict[str, Any],
    event_type: str,
    actor_id: str,
    channels: Iterable[str],
    base_dir: str = "data",
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for channel in channels:
        record = {
            "timestamp": _now_iso(),
            "event_type": event_type,
            "channel": channel,
            "actor_id": actor_id,
            "deadline_id": deadline.get("deadline_id"),
            "deadline_type": deadline.get("deadline_type"),
            "counter_notice_id": deadline.get("counter_notice_id"),
            "due_at": deadline.get("due_at"),
            "status": deadline.get("status"),
        }
        _append(record, base_dir=base_dir)
        records.append(record)
    return records
