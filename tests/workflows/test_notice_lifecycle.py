"""Notice lifecycle tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional
import unittest
from unittest.mock import patch
import uuid

from engine import notice_builder, notice_store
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


class TestNoticeLifecycle(unittest.TestCase):
    def _base_input(self, state: str, evidence_state: str = "locked") -> Dict[str, Any]:
        return {
            "notice_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Example Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {
                "state": evidence_state,
                "lock_hash": "cccccccccccccccccccccccccccccccc",
            },
            "provider_routing": {
                "resolution_status": "provider_confirmed",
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

    def _rejection_context(self) -> Dict[str, Any]:
        return {
            "reason_code": "insufficient_evidence",
            "reason_summary": "Evidence lacks an access timestamp.",
            "follow_up_action": "revise_and_resubmit",
            "entered_by": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "entered_at": "2026-01-20T12:00:00Z",
            "details": "Missing audit hash for capture.",
        }

    def test_reject_requires_context(self) -> None:
        notice = notice_builder.build_canonical_notice(self._base_input("in_review"))
        with self.assertRaises(ValueError):
            notice_builder.reject_notice(notice, {})

    def test_rejected_draft_persists(self) -> None:
        notice = notice_builder.build_canonical_notice(self._base_input("in_review"))
        rejected = notice_builder.reject_notice(notice, self._rejection_context())
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with patch("engine.notice_store._root_dir", return_value=root):
                path = notice_store.save_notice(rejected)
                self.assertTrue(path.exists())
                stored = notice_store.load_notice(rejected.notice_id)
                self.assertEqual(stored["state"], "rejected")

    def test_cannot_promote_without_signature(self) -> None:
        notice = notice_builder.build_canonical_notice(self._base_input("in_review"))
        with self.assertRaises(ValueError):
            notice_builder.promote_to_official(notice, "system")

    def test_cannot_approve_without_official_locked(self) -> None:
        notice = notice_builder.build_canonical_notice(self._base_input("approved", evidence_state="collected"))
        with self.assertRaises(ValueError):
            notice_builder.approve_notice(notice, "cccccccc-cccc-cccc-cccc-cccccccccccc")

    def test_official_notice_immutable(self) -> None:
        notice = notice_builder.build_canonical_notice(self._base_input("approved"))
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with patch("engine.notice_store._root_dir", return_value=root):
                notice_store.save_notice(notice)
                mutated = notice_builder.notice_from_dict(
                    {
                        **notice_builder.notice_to_dict(notice),
                        "copyrighted_works": ["Changed Work"],
                    }
                )
                with self.assertRaises(ValueError):
                    notice_store.save_notice(mutated)

    def test_regenerated_draft_parent_link(self) -> None:
        notice = notice_builder.build_canonical_notice(self._base_input("draft"))
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with patch("engine.notice_store._root_dir", return_value=root):
                notice_store.save_notice(notice)
                with patch(
                    "engine.notice_builder.uuid.uuid4",
                    return_value=uuid.UUID("dddddddd-dddd-dddd-dddd-dddddddddddd"),
                ):
                    regenerated = notice_builder.create_new_draft(
                        from_notice_id=notice.notice_id,
                        actor_id="system",
                        attorney_input_json={"statements": notice.statements},
                        generation_reason="Clarified statements.",
                    )
                self.assertEqual(regenerated.parent_notice_id, notice.notice_id)


if __name__ == "__main__":
    unittest.main()
