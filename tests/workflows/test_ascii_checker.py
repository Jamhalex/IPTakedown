"""ASCII check tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import unittest

from scripts import check_ascii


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


class TestAsciiChecker(unittest.TestCase):
    def test_ascii_check_passes(self) -> None:
        failures = check_ascii.check_paths(check_ascii.collect_target_files())
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
