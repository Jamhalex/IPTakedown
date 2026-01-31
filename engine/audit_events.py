"""Best-effort append-only audit events (CRUD-level)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional


_LOGGER = logging.getLogger(__name__)
_ACTIONS = {"create", "update", "delete"}


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def is_enabled() -> bool:
    return _env_flag("AUDIT_LOG_ENABLED", "false")


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _events_path(base_dir: str = "data") -> Path:
    if base_dir == "data":
        base_path = _root_dir() / "data"
    else:
        base_path = Path(base_dir)
    base_path.mkdir(parents=True, exist_ok=True)
    return base_path / "audit_events.jsonl"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_jsonl(record: Dict[str, Any], base_dir: str) -> None:
    path = _events_path(base_dir)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


def append_event(record: Dict[str, Any], base_dir: str = "data") -> Optional[Dict[str, Any]]:
    if not is_enabled():
        return None
    try:
        _append_jsonl(record, base_dir)
    except Exception as exc:  # best-effort logging only
        _LOGGER.warning("audit_events append failed: %s", exc)
        return None
    return record


def record_crud(
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    before: Dict[str, Any],
    after: Dict[str, Any],
    actor_id: Optional[str] = None,
    org_id: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
    base_dir: str = "data",
) -> Optional[Dict[str, Any]]:
    normalized_action = action if action in _ACTIONS else "update"
    record = {
        "timestamp": _now_iso(),
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": normalized_action,
        "before": before,
        "after": after,
        "actor_id": actor_id,
        "org_id": org_id,
        "meta": meta or {},
    }
    return append_event(record, base_dir=base_dir)
