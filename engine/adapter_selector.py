"""Adapter registry selection and dynamic loading."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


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


# TODO: Add adapter capability registry and selection scoring.

def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _registry_path() -> Path:
    return _root_dir() / "adapters" / "registry.json"


def _load_registry() -> List[Dict[str, Any]]:
    path = _registry_path()
    if not path.exists():
        raise FileNotFoundError("Adapter registry not found.")
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    adapters = payload.get("adapters", [])
    if not isinstance(adapters, list):
        raise ValueError("Adapter registry is invalid.")
    return adapters


def _parse_semver(version: str) -> Tuple[int, int, int]:
    parts = str(version).split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"Invalid adapter version: {version}")
    return int(parts[0]), int(parts[1]), int(parts[2])


def _select_best(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not records:
        raise ValueError("No adapters available for selection.")
    return max(records, key=lambda record: _parse_semver(record.get("version", "0.0.0")))


def select_adapter(provider_id: Optional[str], method: str) -> Dict[str, Any]:
    """Select the best adapter record for the provider and method."""
    candidates = [
        adapter
        for adapter in _load_registry()
        if adapter.get("method") == method and not adapter.get("deprecated", False)
    ]
    if provider_id:
        specific = [adapter for adapter in candidates if adapter.get("provider_id") == provider_id]
        if specific:
            return _select_best(specific)
    generic = [adapter for adapter in candidates if adapter.get("provider_id") is None]
    if generic:
        return _select_best(generic)
    raise ValueError("No matching adapter found.")


def load_adapter(adapter_record: Dict[str, Any]) -> Any:
    """Instantiate the adapter class for the given registry record."""
    entrypoint = adapter_record.get("entrypoint")
    if not entrypoint or ":" not in entrypoint:
        raise ValueError("Adapter entrypoint is invalid.")
    module_path, class_name = entrypoint.split(":", 1)
    module = import_module(module_path)
    adapter_class = getattr(module, class_name, None)
    if adapter_class is None:
        raise ImportError(f"Adapter class not found: {entrypoint}")
    return adapter_class()


def get_adapter(provider_id: Optional[str], method: str) -> Tuple[Dict[str, Any], Any]:
    """Select and instantiate an adapter for the provider and method."""
    record = select_adapter(provider_id, method)
    return record, load_adapter(record)
