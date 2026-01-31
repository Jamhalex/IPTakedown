"""Safety gate enforcement tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional
import unittest

from engine import notice_builder
from tests.workflows.legal_assertions import canonical_legal_assertions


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


# TODO: Expand tests to cover immutable state after sending.


class TestSafetyGates(unittest.TestCase):
    def _base_input(self, evidence_state: str, claim_type: str, state: str = "draft") -> Dict[str, Any]:
        return {
            "notice_id": "11111111-1111-1111-1111-111111111111",
            "claim_type": claim_type,
            "copyrighted_works": ["Example Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {
                "state": evidence_state,
                "lock_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            },
            "provider_routing": {
                "resolution_status": "pending",
                "adapter_id": "adapter_stub_v1",
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "legal_assertions": canonical_legal_assertions(),
            "state": state,
            "client_id": "client-001",
            "work_id": "work-001",
            "authority_id": "authority-001",
        }

    def test_approval_requires_locked_evidence(self) -> None:
        input_payload = self._base_input("collected", "copyright_infringement", state="approved")
        notice = notice_builder.build_canonical_notice(input_payload)
        with self.assertRaises(ValueError):
            notice_builder.approve_notice(notice, "attorney-0001")

    def test_claim_type_is_enforced(self) -> None:
        input_payload = self._base_input("locked", "trademark")
        with self.assertRaises(ValueError):
            notice_builder.build_canonical_notice(input_payload)

    def test_provider_routing_must_be_confirmed(self) -> None:
        input_payload = self._base_input("locked", "copyright_infringement", state="approved")
        notice = notice_builder.build_canonical_notice(input_payload)
        provider = {"provider_id": "google"}
        with self.assertRaises(ValueError):
            notice_builder.build_submission_payload(notice, provider)

    def test_build_requires_legal_assertions(self) -> None:
        payload = self._base_input("locked", "copyright_infringement")
        payload.pop("legal_assertions")
        with self.assertRaises(ValueError):
            notice_builder.build_canonical_notice(payload)

    def test_fair_use_risk_requires_override(self) -> None:
        payload = self._base_input("locked", "copyright_infringement")
        assertions = canonical_legal_assertions()
        assertions["fair_use_risk_flag"] = True
        assertions.pop("fair_use_override", None)
        payload["legal_assertions"] = assertions
        with self.assertRaises(ValueError):
            notice_builder.build_canonical_notice(payload)

    def test_approval_blocks_missing_legal_assertions(self) -> None:
        payload = self._base_input("locked", "copyright_infringement", state="in_review")
        notice = notice_builder.build_canonical_notice(payload)
        broken = replace(notice, legal_assertions={})
        with self.assertRaises(ValueError):
            notice_builder.approve_notice(broken, "attorney-0001")


if __name__ == "__main__":
    unittest.main()
