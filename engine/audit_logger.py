"""Append-only audit logging for state changes."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class ServiceProvider:
    provider_id: str
    legal_name: str
    submission_methods: List[str]
    domain_patterns: List[str]
    constraints: Dict[str, Any]
    record_version: str
    status: str


@dataclass
class EvidencePackage:
    state: str
    lock_hash: str
    item_hashes: List[str] = field(default_factory=list)


@dataclass
class DMCANotice:
    notice_id: str
    claim_type: str
    copyrighted_works: List[str]
    infringing_locations: List[str]
    evidence_package: EvidencePackage
    provider_routing: Dict[str, Any]
    statements: Dict[str, bool]
    state: str
    approved_by: Optional[str] = None


@dataclass
class AdapterResult:
    adapter_id: str
    payload: Dict[str, Any]
    status: str
    errors: List[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


# TODO: Replace with structured event models and signature checks.

def _audit_log_path() -> Path:
    root = Path(__file__).resolve().parents[1]
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "audit.log"


def append_event(
    actor_id: str,
    action: str,
    before: Dict[str, Any],
    after: Dict[str, Any],
    meta: Dict[str, Any],
) -> Dict[str, Any]:
    """Append an audit event to the JSONL log."""
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "actor_id": actor_id,
        "action": action,
        "before": before,
        "after": after,
        "meta": meta,
    }
    log_path = _audit_log_path()
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")
    return record


def load_events(log_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load audit events from the JSONL log without mutation."""
    path = log_path or _audit_log_path()
    if not path.exists():
        return []
    events: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                events.append(payload)
    return events


def build_send_timeline(
    notice_id: str, log_path: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """Reconstruct a notice send timeline from audit logs only."""
    timeline: List[Dict[str, Any]] = []
    if not notice_id:
        return timeline
    for event in load_events(log_path):
        action = event.get("action")
        if action not in {"SEND_INTENT_CREATED", "SEND_CONFIRMED"}:
            continue
        meta = event.get("meta") or {}
        event_notice_id = (
            meta.get("notice_id")
            or (event.get("after") or {}).get("notice_id")
            or (event.get("before") or {}).get("notice_id")
        )
        if str(event_notice_id or "") != notice_id:
            continue
        timeline.append(
            {
                "timestamp": event.get("timestamp"),
                "action": action,
                "actor_id": event.get("actor_id"),
                "notice_id": str(event_notice_id or ""),
                "send_id": meta.get("send_id") or (event.get("after") or {}).get("send_id"),
                "provider_id": meta.get("provider_id"),
                "routed_destination": meta.get("routed_destination"),
                "payload_hash": meta.get("payload_hash")
                or meta.get("payload_hash_sha256"),
                "payload_hash_sha256": meta.get("payload_hash_sha256"),
            }
        )
    return timeline
