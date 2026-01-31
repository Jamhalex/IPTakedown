"""Schema existence and JSON validity checks."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import unittest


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


# TODO: Add schema validation tests when a validator is available.


class TestSchemaFilesExist(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parents[2]

    def test_schema_files_exist(self) -> None:
        required = [
            self.root / "schemas" / "service_provider_registry.schema.json",
            self.root / "schemas" / "dmca_notice.schema.json",
            self.root / "schemas" / "notice_adapter.contract.md",
        ]
        for path in required:
            with self.subTest(path=path):
                self.assertTrue(path.exists(), f"Missing schema artifact: {path}")

    def test_schema_json_valid(self) -> None:
        json_files = [
            self.root / "schemas" / "service_provider_registry.schema.json",
            self.root / "schemas" / "dmca_notice.schema.json",
        ]
        for path in json_files:
            with self.subTest(path=path):
                with path.open("r", encoding="utf-8") as handle:
                    json.load(handle)


if __name__ == "__main__":
    unittest.main()
