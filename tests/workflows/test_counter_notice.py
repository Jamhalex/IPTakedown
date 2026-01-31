"""Counter-notice workflow tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional
import unittest
from unittest.mock import patch

from engine import audit_logger, counter_notice, counter_notice_store, deadlines, escalation, notice_builder, notice_store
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
    matter_id: Optional[str] = None
    signature: Optional[Dict[str, Any]] = None
    official_at: Optional[str] = None
    parent_notice_id: Optional[str] = None
    supersedes_notice_id: Optional[str] = None
    rejection_context: Optional[Dict[str, Any]] = None
    rejection_history: List[Dict[str, Any]] = field(default_factory=list)
    approved_by: Optional[str] = None


@dataclass
class DMCACounterNotice:
    counter_notice_id: str
    original_notice_id: str
    matter_id: str
    provider_id: str
    received_at: str
    source_channel: str = "unknown"
    source_evidence_refs: List[str] = field(default_factory=list)
    alleged_infringer: Dict[str, Any] = field(default_factory=dict)
    signature: Dict[str, Any] = field(default_factory=dict)
    statements: Dict[str, Any] = field(default_factory=dict)
    removed_or_disabled_material_location: List[str] = field(default_factory=list)
    completeness_status: str = "incomplete"
    missing_fields: List[str] = field(default_factory=list)
    notes: Optional[str] = None
    state: str = "incomplete"
    forwarded_to_rightsholder_at: Optional[str] = None
    deadline_policy_applied: Optional[Dict[str, Any]] = None
    restoration_window: Optional[Dict[str, Any]] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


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


class TestCounterNotice(unittest.TestCase):
    def _base_notice_payload(self, evidence_state: str = "locked") -> Dict[str, Any]:
        return {
            "notice_id": "11111111-1111-1111-1111-111111111111",
            "matter_id": "22222222-2222-2222-2222-222222222222",
            "claim_type": "copyright_infringement",
            "copyrighted_works": ["Example Work"],
            "infringing_locations": ["https://example.com/infringe"],
            "evidence_package": {
                "state": evidence_state,
                "lock_hash": "cccccccccccccccccccccccccccccccc",
            },
            "provider_routing": {
                "provider_id": "33333333-3333-3333-3333-333333333333",
                "resolution_status": "provider_confirmed",
                "adapter_id": "adapter_stub_v1",
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "state": "sent",
            "client_id": "client-001",
            "work_id": "work-001",
            "authority_id": "authority-001",
            "legal_assertions": canonical_legal_assertions(),
        }

    def _counter_input(self) -> Dict[str, Any]:
        return {
            "counter_notice_id": "44444444-4444-4444-4444-444444444444",
            "received_at": "2026-01-20T12:00:00Z",
            "source_channel": "email",
            "alleged_infringer": {"name": "Example Person"},
            "signature": {
                "signed_by": "Example Person",
                "signed_at": "2026-01-20T12:00:00Z",
                "type": "electronic",
            },
            "statements": {
                "good_faith_belief_mistake": "I believe the removal was mistaken.",
                "consent_to_jurisdiction": "I consent to jurisdiction.",
            },
            "removed_or_disabled_material_location": ["https://example.com/content"],
        }

    def test_counter_requires_original_notice(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._root_dir", return_value=root), patch(
                "engine.audit_logger._audit_log_path", return_value=audit_path
            ):
                with self.assertRaises(FileNotFoundError):
                    counter_notice.create_counter_notice("missing", "actor", self._counter_input())

    def test_completeness_marks_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._root_dir", return_value=root), patch(
                "engine.audit_logger._audit_log_path", return_value=audit_path
            ):
                notice = notice_builder.build_canonical_notice(self._base_notice_payload())
                notice_store.save_notice(notice)
                payload = self._counter_input()
                payload.pop("statements")
                created = counter_notice.create_counter_notice(notice.notice_id, "actor", payload)
                self.assertEqual(created.completeness_status, "incomplete")
                self.assertIn("statements.good_faith_belief_mistake", created.missing_fields)

    def test_forward_requires_complete_counter_notice(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._root_dir", return_value=root), patch(
                "engine.audit_logger._audit_log_path", return_value=audit_path
            ):
                notice = notice_builder.build_canonical_notice(self._base_notice_payload())
                notice_store.save_notice(notice)
                payload = self._counter_input()
                payload.pop("statements")
                created = counter_notice.create_counter_notice(notice.notice_id, "actor", payload)
                with self.assertRaises(ValueError):
                    escalation.forward_to_rightsholder(created, "2026-01-02T00:00:00Z", "actor")

    def test_default_business_day_deadlines(self) -> None:
        policy = dict(deadlines.DEFAULT_POLICY)
        window = deadlines.compute_restoration_window("2026-01-01T00:00:00Z", None, policy)
        self.assertEqual(window["earliest_at"], "2026-01-15T00:00:00+00:00")
        self.assertEqual(window["latest_at"], "2026-01-21T00:00:00+00:00")
        self.assertEqual(window["estimated_from"], "received_at")

    def test_business_days_skip_weekend(self) -> None:
        policy = {
            "deadline_mode": "business_days",
            "min_days": 1,
            "max_days": 1,
            "timezone": "UTC",
        }
        window = deadlines.compute_restoration_window("2026-01-16T00:00:00Z", None, policy)
        self.assertTrue(
            window["earliest_at"].startswith(("2026-01-19", "2026-01-20"))
        )
        self.assertTrue(
            window["latest_at"].startswith(("2026-01-19", "2026-01-20"))
        )

    def test_litigation_hold_requires_locked_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._root_dir", return_value=root), patch(
                "engine.audit_logger._audit_log_path", return_value=audit_path
            ):
                notice = notice_builder.build_canonical_notice(self._base_notice_payload("collected"))
                notice_store.save_notice(notice)
                created = counter_notice.create_counter_notice(notice.notice_id, "actor", self._counter_input())
                awaiting = replace(created, state="awaiting_attorney_decision")
                with self.assertRaises(ValueError):
                    escalation.set_litigation_hold(awaiting, "actor")

    def test_request_more_info_requires_summary(self) -> None:
        created = counter_notice.counter_notice_from_dict(
            {
                **self._counter_input(),
                "counter_notice_id": "55555555-5555-5555-5555-555555555555",
                "original_notice_id": "66666666-6666-6666-6666-666666666666",
                "matter_id": "77777777-7777-7777-7777-777777777777",
                "provider_id": "88888888-8888-8888-8888-888888888888",
                "state": "awaiting_attorney_decision",
                "completeness_status": "complete",
                "missing_fields": [],
                "created_at": "2026-01-20T12:00:00Z",
                "created_by": "actor",
                "updated_at": "2026-01-20T12:00:00Z",
                "updated_by": "actor",
            }
        )
        with self.assertRaises(ValueError):
            escalation.request_more_info(created, "actor", " ")

    def test_audit_events_appended(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._root_dir", return_value=root), patch(
                "engine.audit_logger._audit_log_path", return_value=audit_path
            ):
                notice = notice_builder.build_canonical_notice(self._base_notice_payload())
                notice_store.save_notice(notice)
                counter_notice.create_counter_notice(notice.notice_id, "actor", self._counter_input())
                self.assertTrue(audit_path.exists())
                lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
                self.assertTrue(any("COUNTER_NOTICE_CREATED" in line for line in lines))

    def test_forward_logs_validation_and_deadlines(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            audit_path = root / "data" / "audit.log"
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with patch("engine.notice_store._root_dir", return_value=root), patch(
                "engine.audit_logger._audit_log_path", return_value=audit_path
            ):
                notice = notice_builder.build_canonical_notice(self._base_notice_payload())
                notice_store.save_notice(notice)
                created = counter_notice.create_counter_notice(notice.notice_id, "actor", self._counter_input())
                updated = escalation.forward_to_rightsholder(created, "2026-01-02T00:00:00Z", "actor")
                self.assertEqual(updated.state, "forwarded_to_rightsholder")
                self.assertEqual(updated.deadline_policy_applied["deadline_mode"], "business_days")
                self.assertEqual(updated.restoration_window["earliest_at"], "2026-01-16T00:00:00+00:00")
                self.assertEqual(updated.restoration_window["latest_at"], "2026-01-22T00:00:00+00:00")
                self.assertEqual(
                    updated.restoration_window["estimated_from"], "forwarded_to_rightsholder_at"
                )
                lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
                self.assertTrue(any("COUNTER_NOTICE_VALIDATED" in line for line in lines))
                self.assertTrue(any("COUNTER_NOTICE_FORWARDED" in line for line in lines))
                self.assertTrue(any("DEADLINES_COMPUTED" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
