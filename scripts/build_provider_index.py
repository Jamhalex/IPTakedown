"""Build provider registry index for faster lookups."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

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


# TODO: Add schema validation for provider entries.


def _registry_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "registry" / "providers"


def _load_providers() -> List[Dict[str, Any]]:
    providers: List[Dict[str, Any]] = []
    for path in sorted(_registry_dir().glob("*.json")):
        if path.name == "index.json":
            continue
        with path.open("r", encoding="utf-8") as handle:
            provider = json.load(handle)
        providers.append(
            {
                "provider_id": provider.get("provider_id"),
                "legal_name": provider.get("legal_name"),
                "domain_suffixes": list(provider.get("domain_patterns", [])),
                "submission_methods": list(provider.get("submission_methods", [])),
                "constraints": dict(provider.get("constraints", {})),
                "status": provider.get("status"),
            }
        )
    providers.sort(key=lambda item: ((item.get("legal_name") or "").lower(), item.get("provider_id") or ""))
    return providers


def build_index() -> Dict[str, Any]:
    providers = _load_providers()
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "providers": providers,
    }
    output_path = _registry_dir() / "index.json"
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, ensure_ascii=True, indent=2)

    audit_logger.append_event(
        actor_id="system",
        action="PROVIDER_INDEX_BUILT",
        before={},
        after={"index_path": str(output_path)},
        meta={
            "provider_count": len(providers),
            "output_file": str(output_path),
        },
    )
    return payload


def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print(json.dumps({"ok": False, "error": "Usage: build_provider_index.py"}))
        return 1
    payload = build_index()
    print(json.dumps({"ok": True, "provider_count": len(payload["providers"])}, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
