"""Post-send verification observations (manual, no crawling)."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, Optional

from engine import audit_logger


ALLOWED_STATUSES = {"removed", "still_live", "unknown"}


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _post_send_dir() -> Path:
    path = _root_dir() / "data" / "post_send"
    path.mkdir(parents=True, exist_ok=True)
    return path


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


def record_observation(
    notice_id: str,
    url: str,
    observed_status: str,
    observed_at: str,
    actor_id: str,
    evidence_ref: Optional[str] = None,
) -> Dict[str, Any]:
    if observed_status not in ALLOWED_STATUSES:
        raise ValueError("observed_status is invalid.")
    _validate_iso8601(observed_at, "observed_at")
    if not str(url or "").strip():
        raise ValueError("url is required.")

    record = {
        "notice_id": notice_id,
        "url": url,
        "observed_status": observed_status,
        "observed_at": observed_at,
        "actor_id": actor_id,
        "evidence_ref": evidence_ref,
    }

    path = _post_send_dir() / f"{notice_id}.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")

    audit_logger.append_event(
        actor_id=actor_id,
        action="POST_SEND_OBSERVATION_RECORDED",
        before={},
        after={"notice_id": notice_id, "observed_status": observed_status},
        meta={"url": url, "observed_status": observed_status},
    )
    return record
