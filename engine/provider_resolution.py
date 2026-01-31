"""Provider resolution using local registry entries."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from engine import audit_logger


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


OverrideRecord = Dict[str, Any]


# TODO: Add normalization rules for complex provider routing.

def _registry_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "registry" / "providers"


def _index_path() -> Path:
    return _registry_dir() / "index.json"


def _normalize_domain(url_or_domain: str) -> str:
    value = url_or_domain.strip()
    if "://" not in value:
        value = f"http://{value}"
    parsed = urlparse(value)
    host = parsed.netloc or parsed.path
    if "@" in host:
        host = host.split("@", 1)[1]
    if ":" in host:
        host = host.split(":", 1)[0]
    return host.strip().strip(".").lower()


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
            provider = json.load(handle)
        provider["domain_suffixes"] = list(provider.get("domain_patterns", []))
        providers.append(provider)
    return providers


def _load_registry() -> List[Dict[str, Any]]:
    indexed = _load_index()
    if indexed is not None:
        return indexed
    return _load_registry_fallback()


def rank_candidates(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sort candidates by longest matched suffix then legal name."""
    return sorted(
        candidates,
        key=lambda item: (-len(item.get("matched_suffix", "")), item.get("legal_name", "")),
    )


def _match_provider(domain: str, provider: Dict[str, Any]) -> Optional[str]:
    matched_suffix = None
    for suffix in provider.get("domain_suffixes", []) or []:
        suffix_value = suffix.lower().strip(".")
        if not suffix_value:
            continue
        if domain == suffix_value or domain.endswith(f".{suffix_value}"):
            if matched_suffix is None or len(suffix_value) > len(matched_suffix):
                matched_suffix = suffix_value
    return matched_suffix


def resolve_provider(url: str) -> Dict[str, Any]:
    """Resolve a provider for the given URL or domain using suffix matching."""
    normalized_domain = _normalize_domain(url)
    candidates: List[Dict[str, Any]] = []
    for provider in _load_registry():
        matched_suffix = _match_provider(normalized_domain, provider)
        if matched_suffix:
            candidates.append(
                {
                    "provider_id": provider.get("provider_id"),
                    "legal_name": provider.get("legal_name"),
                    "matched_suffix": matched_suffix,
                    "submission_methods": provider.get("submission_methods", []),
                    "constraints": provider.get("constraints", {}),
                    "status": provider.get("status"),
                }
            )

    if not candidates:
        return {
            "provider_id": None,
            "resolution_status": "provider_unknown",
            "normalized_domain": normalized_domain,
        }

    ordered = rank_candidates(candidates)
    if len(ordered) > 1:
        return {
            "provider_id": None,
            "resolution_status": "provider_ambiguous",
            "normalized_domain": normalized_domain,
            "candidates": ordered,
        }

    match = ordered[0]
    return {
        "provider_id": match.get("provider_id"),
        "resolution_status": "provider_confirmed",
        "normalized_domain": normalized_domain,
        "matched_rule": match.get("matched_suffix"),
    }


def _provider_exists(provider_id: str) -> bool:
    for provider in _load_registry():
        if provider.get("provider_id") == provider_id:
            return True
    return False


def _validate_override(override: OverrideRecord) -> None:
    reason = str(override.get("reason", "")).strip()
    if not reason:
        raise ValueError("Override reason must be provided.")

    method = override.get("selected_submission_method")
    allowed = {"email", "web_form", "api", "postal_mail", "fax"}
    if method not in allowed:
        raise ValueError("Override selected_submission_method is invalid.")

    required_fields = ["actor_id", "selected_provider_id", "timestamp"]
    missing = [field for field in required_fields if not override.get(field)]
    if missing:
        raise ValueError(f"Override missing required fields: {', '.join(missing)}")


def _has_non_ascii(value: str) -> bool:
    try:
        value.encode("ascii")
    except UnicodeEncodeError:
        return True
    return False


def apply_manual_override(
    resolution_result: Dict[str, Any], override: OverrideRecord
) -> Dict[str, Any]:
    """Apply a manual override to ambiguous or unknown resolutions."""
    status = resolution_result.get("resolution_status")
    if status not in {"provider_ambiguous", "provider_unknown"}:
        raise ValueError("Manual override only allowed for ambiguous or unknown providers.")

    _validate_override(override)
    selected_provider_id = override.get("selected_provider_id")

    if status == "provider_ambiguous":
        candidates = resolution_result.get("candidates")
        if not candidates:
            raise ValueError("Ambiguous resolution requires candidate list for override.")
        candidate_ids = {candidate.get("provider_id") for candidate in candidates}
        if selected_provider_id not in candidate_ids:
            raise ValueError("Override provider must be selected from candidates.")
        candidate_count = len(candidates)
    else:
        if not _provider_exists(selected_provider_id):
            raise ValueError("Override provider must exist in registry for unknown domains.")
        candidate_count = 0

    updated = dict(resolution_result)
    updated["provider_id"] = selected_provider_id
    updated["override"] = {
        "actor_id": override.get("actor_id"),
        "reason": str(override.get("reason", "")).strip(),
        "selected_provider_id": selected_provider_id,
        "selected_submission_method": override.get("selected_submission_method"),
        "timestamp": override.get("timestamp"),
    }
    ascii_warning_fields = []
    if _has_non_ascii(updated["override"]["reason"]):
        ascii_warning_fields.append("reason")

    audit_logger.append_event(
        actor_id=override.get("actor_id"),
        action="PROVIDER_OVERRIDE_APPLIED",
        before=resolution_result,
        after=updated,
        meta={
            "normalized_domain": resolution_result.get("normalized_domain"),
            "selected_provider_id": selected_provider_id,
            "reason": updated["override"]["reason"],
            "previous_status": status,
            "candidate_count": candidate_count,
            "ascii_warning_fields": ascii_warning_fields,
        },
    )

    return updated


def build_override_record(
    actor_id: str,
    reason: str,
    selected_provider_id: str,
    selected_submission_method: str,
) -> OverrideRecord:
    """Helper to build override records for CLI or tests."""
    return {
        "actor_id": actor_id,
        "reason": reason,
        "selected_provider_id": selected_provider_id,
        "selected_submission_method": selected_submission_method,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
