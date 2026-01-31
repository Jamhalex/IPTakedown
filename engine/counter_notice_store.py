"""Persistence for counter-notice records."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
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
    matter_id: Optional[str] = None
    signature: Optional[Dict[str, Any]] = None
    official_at: Optional[str] = None
    parent_notice_id: Optional[str] = None
    supersedes_notice_id: Optional[str] = None
    rejection_context: Optional[Dict[str, Any]] = None
    rejection_history: List[Dict[str, Any]] = field(default_factory=list)
    approved_by: Optional[str] = None


@dataclass
class DMCACounterNotice:
    counter_notice_id: str
    original_notice_id: str
    matter_id: str
    provider_id: str
    received_at: str
    source_channel: str = "unknown"
    source_evidence_refs: List[str] = field(default_factory=list)
    alleged_infringer: Dict[str, Any] = field(default_factory=dict)
    signature: Dict[str, Any] = field(default_factory=dict)
    statements: Dict[str, Any] = field(default_factory=dict)
    removed_or_disabled_material_location: List[str] = field(default_factory=list)
    completeness_status: str = "incomplete"
    missing_fields: List[str] = field(default_factory=list)
    notes: Optional[str] = None
    state: str = "incomplete"
    forwarded_to_rightsholder_at: Optional[str] = None
    deadline_policy_applied: Optional[Dict[str, Any]] = None
    restoration_window: Optional[Dict[str, Any]] = None
    validated_at: Optional[str] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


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


# TODO: Add file integrity hashes for counter-notice records.


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _counter_dir() -> Path:
    path = _root_dir() / "data" / "counter_notices"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _as_counter_dict(counter_notice: Any) -> Dict[str, Any]:
    if is_dataclass(counter_notice):
        return asdict(counter_notice)
    if isinstance(counter_notice, dict):
        return dict(counter_notice)
    raise TypeError("counter_notice must be a dataclass or dict")


def save_counter_notice(counter_notice: Any) -> Path:
    counter_dict = _as_counter_dict(counter_notice)
    counter_id = counter_dict.get("counter_notice_id")
    if not counter_id:
        raise ValueError("counter_notice_id is required.")

    counter_dir = _counter_dir()
    if counter_dict.get("state") == "closed":
        path = counter_dir / f"{counter_id}__closed.json"
        if path.exists():
            return path
        with path.open("w", encoding="utf-8") as handle:
            json.dump(counter_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)
        return path

    path = counter_dir / f"{counter_id}.json"
    with path.open("w", encoding="utf-8") as handle:
        json.dump(counter_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)
    return path


def load_counter_notice(counter_notice_id: str) -> Dict[str, Any]:
    counter_dir = _counter_dir()
    closed_path = counter_dir / f"{counter_notice_id}__closed.json"
    open_path = counter_dir / f"{counter_notice_id}.json"

    if closed_path.exists():
        with closed_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    if open_path.exists():
        with open_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    raise FileNotFoundError(f"Counter notice not found: {counter_notice_id}")
