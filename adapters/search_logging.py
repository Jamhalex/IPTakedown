"""Append-only logging for search provider events."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass
class SearchEvent:
    event_id: str
    org_id: str
    client_id: str
    hunt_id: str
    actor: str
    provider: str
    query: str
    targets: list[str]
    timestamp: str
    response_summary: Dict[str, Any]
    raw_payload_sha256: str


def append_search_event(
    data_dir: Path,
    event: SearchEvent,
    *,
    raw_payload: Optional[str] = None,
    store_raw_payload: bool = False,
) -> None:
    log_path = _search_events_path(data_dir)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    record = asdict(event)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True, sort_keys=True))
        handle.write("\n")

    if store_raw_payload and raw_payload is not None:
        payload_dir = _search_payload_dir(data_dir)
        payload_dir.mkdir(parents=True, exist_ok=True)
        payload_path = payload_dir / f"{event.event_id}.json"
        payload_path.write_text(raw_payload, encoding="utf-8")


def _search_events_path(data_dir: Path) -> Path:
    return data_dir / "rights" / "search_events.jsonl"


def _search_payload_dir(data_dir: Path) -> Path:
    return data_dir / "rights" / "search_payloads"
