"""Notice persistence for draft and official records."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import audit_events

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
    # Canonical references to evidence engine records.
    # Default empty list prevents immutability false-positives when older
    # stored notices lack this field.
    evidence_ids: List[str] = field(default_factory=list)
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
    client_id: Optional[str] = None
    work_id: Optional[str] = None
    authority_id: Optional[str] = None
    signature: Optional[Dict[str, Any]] = None
    official_at: Optional[str] = None
    parent_notice_id: Optional[str] = None
    supersedes_notice_id: Optional[str] = None
    rejection_context: Optional[Dict[str, Any]] = None
    rejection_history: List[Dict[str, Any]] = field(default_factory=list)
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


IMMUTABLE_CONTENT_STATES = {"approved", "sent"}
CORE_FIELDS = {
    "claim_type",
    "copyrighted_works",
    "infringing_locations",
    "evidence_package",
    "provider_routing",
    "statements",
    "matter_id",
    "client_id",
    "work_id",
    "authority_id",
}


# TODO: Add file integrity hashes for stored notices.

def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _notices_dir() -> Path:
    path = _root_dir() / "data" / "notices"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _as_notice_dict(notice: Any) -> Dict[str, Any]:
    if is_dataclass(notice):
        return asdict(notice)
    if isinstance(notice, dict):
        return dict(notice)
    raise TypeError("notice must be a dataclass or dict")


def _extract_core_fields(notice: Dict[str, Any]) -> Dict[str, Any]:
    core: Dict[str, Any] = {}
    for key in CORE_FIELDS:
        value = notice.get(key)
        if key == "evidence_package" and isinstance(value, dict):
            normalized = dict(value)
            normalized.setdefault("item_hashes", [])
            normalized.setdefault("evidence_ids", [])
            core[key] = normalized
        else:
            core[key] = value
    return core


def save_notice(notice: Any) -> Path:
    """Persist a notice. Draft-like states overwrite; official states are immutable."""
    notice_dict = _as_notice_dict(notice)
    notice_id = notice_dict.get("notice_id")
    if not notice_id:
        raise ValueError("notice_id is required to save a notice.")

    notices_dir = _notices_dir()
    state = notice_dict.get("state")
    is_official = state in IMMUTABLE_CONTENT_STATES

    filename = f"{notice_id}__official.json" if is_official else f"{notice_id}.json"
    path = notices_dir / filename
    existed = path.exists()
    before: Dict[str, Any] = {}

    if is_official and existed:
        with path.open("r", encoding="utf-8") as handle:
            existing = json.load(handle)
        if _extract_core_fields(existing) != _extract_core_fields(notice_dict):
            raise ValueError("Approved/sent notice content is immutable.")
        before = existing

    with path.open("w", encoding="utf-8") as handle:
        json.dump(notice_dict, handle, sort_keys=True, ensure_ascii=True, indent=2)

    audit_events.record_crud(
        entity_type="notice",
        entity_id=str(notice_id),
        action="update" if existed else "create",
        before=before,
        after=notice_dict,
        actor_id=notice_dict.get("approved_by"),
        meta={"state": state, "record_type": "official" if is_official else "draft"},
        base_dir=str(notices_dir.parent),
    )
    return path


def load_notice(notice_id: str) -> Dict[str, Any]:
    """Load a notice by id, preferring official records if available."""
    notices_dir = _notices_dir()
    official_path = notices_dir / f"{notice_id}__official.json"
    draft_path = notices_dir / f"{notice_id}.json"

    if official_path.exists():
        with official_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    if draft_path.exists():
        with draft_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    raise FileNotFoundError(f"Notice not found: {notice_id}")
