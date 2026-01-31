"""WHOIS lookup stub (no network calls)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import sys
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


# TODO: Integrate with approved WHOIS data sources.

def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print(json.dumps({"ok": False, "error": "Usage: whois_lookup.py <domain>"}))
        return 1

    domain = argv[1].strip().lower()
    payload = {
        "domain": domain,
        "registrar": "placeholder-registrar",
        "created": "1970-01-01",
        "expires": "1970-01-01",
        "notes": "Stub output. No network calls performed.",
    }
    print(json.dumps(payload, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
