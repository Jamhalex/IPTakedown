"""Deadline computation for counter-notice restoration windows."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

try:  # optional dependency for US federal holiday calendars
    import holidays as holidays_lib
except ImportError:  # pragma: no cover - optional dependency
    holidays_lib = None  # type: ignore[assignment]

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


DEFAULT_POLICY = {
    "deadline_mode": "business_days",
    "min_days": 10,
    "max_days": 14,
    "timezone": "UTC",
}


DEFAULT_HOLIDAY_CALENDAR = "US"


def _registry_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "registry" / "providers"


def _index_path() -> Path:
    return _registry_dir() / "index.json"


def _load_index() -> Optional[List[Dict[str, Any]]]:
    path = _index_path()
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return list(payload.get("providers", []))


def _load_registry_fallback() -> List[Dict[str, Any]]:
    providers: List[Dict[str, Any]] = []
    for path in sorted(_registry_dir().glob("*.json")):
        if path.name == "index.json":
            continue
        with path.open("r", encoding="utf-8") as handle:
            providers.append(json.load(handle))
    return providers


def _load_registry() -> List[Dict[str, Any]]:
    indexed = _load_index()
    if indexed is not None:
        return indexed
    return _load_registry_fallback()


def _parse_iso8601(value: str) -> datetime:
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    parsed = datetime.fromisoformat(candidate)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _format_iso8601(value: datetime) -> str:
    return value.isoformat()


def _holiday_dates(policy: Dict[str, Any], start: datetime, end: datetime) -> set[date]:
    if holidays_lib is None:
        return set()
    calendar_key = str(
        policy.get("holiday_calendar") or policy.get("jurisdiction") or DEFAULT_HOLIDAY_CALENDAR
    ).upper()
    years = list(range(start.year, end.year + 1))
    try:
        if hasattr(holidays_lib, "country_holidays"):
            calendar = holidays_lib.country_holidays(calendar_key, years=years)
        else:
            if calendar_key not in {"US", "USA", "UNITEDSTATES"}:
                return set()
            calendar = holidays_lib.UnitedStates(years=years)
    except Exception:
        return set()
    return {day for day in calendar.keys()}


def _add_business_days(
    start: datetime, days: int, holiday_calendar: Optional[set[date]] = None
) -> datetime:
    current = start
    remaining = days
    holiday_calendar = holiday_calendar or set()
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5 and current.date() not in holiday_calendar:
            remaining -= 1
    return current


def _normalize_policy(policy: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    normalized = dict(DEFAULT_POLICY)
    if policy:
        normalized.update(policy)
    if normalized["deadline_mode"] not in {"calendar_days", "business_days"}:
        raise ValueError("deadline_mode is invalid.")
    return normalized


def get_policy_for_provider(provider_id: str) -> Dict[str, Any]:
    for provider in _load_registry():
        if provider.get("provider_id") == provider_id:
            constraints = provider.get("constraints", {})
            return _normalize_policy(constraints.get("deadline_policy"))
    return dict(DEFAULT_POLICY)


def compute_restoration_window(
    received_at: str,
    forwarded_to_rightsholder_at: Optional[str],
    policy: Dict[str, Any],
) -> Dict[str, Any]:
    if forwarded_to_rightsholder_at:
        base = _parse_iso8601(forwarded_to_rightsholder_at)
        estimated_from = "forwarded_to_rightsholder_at"
    else:
        base = _parse_iso8601(received_at)
        estimated_from = "received_at"

    min_days = int(policy.get("min_days", DEFAULT_POLICY["min_days"]))
    max_days = int(policy.get("max_days", DEFAULT_POLICY["max_days"]))

    if policy.get("deadline_mode") == "business_days":
        horizon = base + timedelta(days=max_days * 3)
        holiday_calendar = _holiday_dates(policy, base, horizon)
        earliest = _add_business_days(base, min_days, holiday_calendar=holiday_calendar)
        latest = _add_business_days(base, max_days, holiday_calendar=holiday_calendar)
    else:
        earliest = base + timedelta(days=min_days)
        latest = base + timedelta(days=max_days)

    return {
        "earliest_at": _format_iso8601(earliest),
        "latest_at": _format_iso8601(latest),
        "estimated_from": estimated_from,
    }
