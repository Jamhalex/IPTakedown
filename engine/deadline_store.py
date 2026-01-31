"""Persistence for statutory deadline records."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

from engine import audit_logger


DEADLINE_TYPES = {"REINSTATEMENT_10_14_BD"}
DEADLINE_STATUSES = {"open", "warned", "missed", "met"}


@dataclass
class DeadlineRecord:
    deadline_id: str
    counter_notice_id: str
    deadline_type: str
    due_at: str
    status: str = "open"
    notice_id: Optional[str] = None
    provider_id: Optional[str] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None
    warned_at: Optional[str] = None
    missed_at: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _deadlines_dir(base_dir: str = "data") -> Path:
    if base_dir == "data":
        path = _root_dir() / "data" / "deadlines"
    else:
        path = Path(base_dir) / "deadlines"
    path.mkdir(parents=True, exist_ok=True)
    return path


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


def _as_deadline_dict(deadline: Any) -> Dict[str, Any]:
    if is_dataclass(deadline):
        return asdict(deadline)
    if isinstance(deadline, dict):
        return dict(deadline)
    raise TypeError("deadline must be a dataclass or dict")


def new_deadline_id() -> str:
    return str(uuid.uuid4())


def save_deadline(deadline: Any, base_dir: str = "data") -> Path:
    payload = _as_deadline_dict(deadline)
    deadline_id = payload.get("deadline_id")
    if not deadline_id:
        raise ValueError("deadline_id is required.")
    path = _deadlines_dir(base_dir) / f"{deadline_id}.json"
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)
    return path


def load_deadline(deadline_id: str, base_dir: str = "data") -> Dict[str, Any]:
    path = _deadlines_dir(base_dir) / f"{deadline_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Deadline not found: {deadline_id}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def list_deadlines(
    base_dir: str = "data",
    status: Optional[str] = None,
    deadline_type: Optional[str] = None,
    counter_notice_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for path in sorted(_deadlines_dir(base_dir).glob("*.json")):
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            continue
        if status and payload.get("status") != status:
            continue
        if deadline_type and payload.get("deadline_type") != deadline_type:
            continue
        if counter_notice_id and str(payload.get("counter_notice_id") or "") != counter_notice_id:
            continue
        records.append(payload)
    return records


def find_deadline_for_counter(
    counter_notice_id: str,
    deadline_type: str,
    base_dir: str = "data",
) -> Optional[Dict[str, Any]]:
    if not counter_notice_id:
        return None
    for record in list_deadlines(
        base_dir=base_dir, deadline_type=deadline_type, counter_notice_id=counter_notice_id
    ):
        return record
    return None


def create_deadline(
    *,
    counter_notice_id: str,
    deadline_type: str,
    due_at: str,
    actor_id: str,
    base_dir: str = "data",
    notice_id: Optional[str] = None,
    provider_id: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if deadline_type not in DEADLINE_TYPES:
        raise ValueError("deadline_type is invalid.")
    if not counter_notice_id:
        raise ValueError("counter_notice_id is required.")
    if not actor_id:
        raise ValueError("actor_id is required.")
    _validate_iso8601(due_at, "due_at")

    existing = find_deadline_for_counter(counter_notice_id, deadline_type, base_dir=base_dir)
    if existing:
        return dict(existing)

    timestamp = _now_iso()
    record = DeadlineRecord(
        deadline_id=new_deadline_id(),
        counter_notice_id=counter_notice_id,
        deadline_type=deadline_type,
        due_at=due_at,
        status="open",
        notice_id=notice_id,
        provider_id=provider_id,
        created_at=timestamp,
        created_by=actor_id,
        updated_at=timestamp,
        updated_by=actor_id,
        meta=dict(meta or {}),
    )
    saved_path = save_deadline(record, base_dir=base_dir)
    audit_logger.append_event(
        actor_id=actor_id,
        action="COUNTER_DEADLINE_CREATED",
        before={},
        after=asdict(record),
        meta={
            "deadline_id": record.deadline_id,
            "deadline_type": deadline_type,
            "counter_notice_id": counter_notice_id,
            "due_at": due_at,
            "saved_path": str(saved_path),
        },
    )
    return asdict(record)


def update_deadline_status(
    deadline_id: str,
    status: str,
    actor_id: str,
    *,
    base_dir: str = "data",
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if status not in DEADLINE_STATUSES:
        raise ValueError("status is invalid.")
    if not actor_id:
        raise ValueError("actor_id is required.")

    current = load_deadline(deadline_id, base_dir=base_dir)
    if current.get("status") == status:
        return dict(current)

    before = dict(current)
    timestamp = _now_iso()
    updated = dict(current)
    updated["status"] = status
    updated["updated_at"] = timestamp
    updated["updated_by"] = actor_id
    if status == "warned":
        updated["warned_at"] = timestamp
    if status == "missed":
        updated["missed_at"] = timestamp
    if meta:
        merged = dict(updated.get("meta") or {})
        merged.update(meta)
        updated["meta"] = merged

    save_deadline(updated, base_dir=base_dir)

    action = "DEADLINE_STATUS_UPDATED"
    if status == "warned":
        action = "COUNTER_DEADLINE_WARNED"
    if status == "missed":
        action = "COUNTER_DEADLINE_MISSED"

    audit_logger.append_event(
        actor_id=actor_id,
        action=action,
        before=before,
        after=updated,
        meta={
            "deadline_id": deadline_id,
            "deadline_type": updated.get("deadline_type"),
            "counter_notice_id": updated.get("counter_notice_id"),
            "due_at": updated.get("due_at"),
        },
    )
    return updated
