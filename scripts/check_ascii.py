"""Check repo-controlled files for non-ASCII characters."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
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


# TODO: Expand checks to cover additional repo-controlled files.


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _is_ascii(path: Path) -> bool:
    data = path.read_bytes()
    return all(byte < 128 for byte in data)


def collect_target_files() -> List[Path]:
    root = _root_dir()
    targets: List[Path] = []
    targets.append(root / "README.md")
    audit_log = root / "data" / "audit.log"
    if audit_log.exists():
        targets.append(audit_log)
    targets.extend(sorted((root / "registry" / "providers").glob("*.json")))
    targets.extend(sorted((root / "schemas").glob("*.json")))
    return targets


def check_paths(paths: List[Path]) -> List[str]:
    failures: List[str] = []
    for path in paths:
        if not path.exists():
            continue
        if not _is_ascii(path):
            failures.append(str(path))
    return failures


def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print(json.dumps({"ok": False, "error": "Usage: check_ascii.py"}))
        return 1
    failures = check_paths(collect_target_files())
    if failures:
        print(json.dumps({"ok": False, "non_ascii_files": failures}, sort_keys=True, ensure_ascii=True))
        return 1
    print(json.dumps({"ok": True}, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
