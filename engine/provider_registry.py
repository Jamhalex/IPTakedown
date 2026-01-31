"""Provider registry lookup helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _registry_dir() -> Path:
    root = Path(__file__).resolve().parents[2]
    candidate = root / "registry" / "providers"
    if candidate.exists():
        return candidate
    return Path(__file__).resolve().parents[1] / "registry" / "providers"


def _index_path() -> Path:
    return _registry_dir() / "index.json"


def _load_index() -> Optional[List[Dict[str, Any]]]:
    path = _index_path()
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    providers = payload.get("providers", [])
    if not isinstance(providers, list):
        raise ValueError("Provider registry index is invalid.")
    return providers


def _load_registry_fallback() -> List[Dict[str, Any]]:
    providers: List[Dict[str, Any]] = []
    for path in sorted(_registry_dir().glob("*.json")):
        if path.name == "index.json":
            continue
        with path.open("r", encoding="utf-8") as handle:
            provider = json.load(handle)
        providers.append(provider)
    return providers


def _load_registry() -> List[Dict[str, Any]]:
    indexed = _load_index()
    if indexed is not None:
        return indexed
    return _load_registry_fallback()


def load_provider(provider_id: str) -> Dict[str, Any]:
    if not provider_id:
        raise ValueError("provider_id is required.")
    for provider in _load_registry():
        if provider.get("provider_id") == provider_id:
            domain_patterns = provider.get("domain_patterns") or provider.get("domain_suffixes") or []
            return {
                "provider_id": provider.get("provider_id"),
                "legal_name": provider.get("legal_name"),
                "submission_methods": provider.get("submission_methods", []),
                "domain_patterns": list(domain_patterns),
                "constraints": provider.get("constraints", {}) or {},
                "contact_email": provider.get("contact_email"),
                "web_form_url": provider.get("web_form_url")
                or provider.get("form_url")
                or provider.get("submission_url")
                or provider.get("contact_url"),
                "record_version": provider.get("record_version") or "v1",
                "status": provider.get("status"),
            }
    raise ValueError(f"Provider not found: {provider_id}")
