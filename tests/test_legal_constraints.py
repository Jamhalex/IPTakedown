"""Legal-constraint tests for US DMCA compliance gates."""

from __future__ import annotations

from pathlib import Path

import pytest

from engine import counter_deadlines, deadline_store, notice_builder, payload_builder
from engine import audit_logger, rights_registry
from engine.counter_notice import DMCACounterNotice


def test_attorney_approval_required_for_payloads() -> None:
    with pytest.raises(ValueError, match="approved"):
        payload_builder.build_payload({"state": "draft"}, provider={})

    with pytest.raises(ValueError, match="approved_by"):
        payload_builder.build_payload({"state": "approved"}, provider={})


def test_counter_notice_creates_reinstatement_deadline(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("COUNTER_WORKFLOW_ENABLED", "true")
    monkeypatch.setattr(audit_logger, "append_event", lambda *args, **kwargs: {})

    counter_notice = DMCACounterNotice(
        counter_notice_id="counter-001",
        original_notice_id="notice-001",
        matter_id="matter-001",
        provider_id="provider-test",
        received_at="2026-01-15T12:00:00+00:00",
        state="received",
    )

    record = counter_deadlines.create_reinstatement_deadline(
        counter_notice,
        actor_id="attorney-001",
        base_dir=str(tmp_path),
    )

    assert record is not None
    assert record["deadline_type"] == counter_deadlines.DEFAULT_DEADLINE_TYPE
    assert record["status"] == "open"

    override_attempt = deadline_store.create_deadline(
        counter_notice_id=counter_notice.counter_notice_id,
        deadline_type=counter_deadlines.DEFAULT_DEADLINE_TYPE,
        due_at="2026-02-10T00:00:00+00:00",
        actor_id="attorney-001",
        base_dir=str(tmp_path),
    )
    assert override_attempt["due_at"] == record["due_at"]

    with pytest.raises(ValueError, match="status is invalid"):
        deadline_store.update_deadline_status(
            record["deadline_id"],
            "skipped",
            actor_id="attorney-001",
            base_dir=str(tmp_path),
        )


def test_audit_log_is_append_only() -> None:
    root = Path(__file__).resolve().parents[1]
    schema_path = root / "db" / "schema" / "0005_audit_events_append_only.sql"
    assert schema_path.exists(), "audit_events append-only migration missing"

    sql = schema_path.read_text(encoding="utf-8")
    assert "deny_mutation_audit_events" in sql
    assert "RAISE EXCEPTION 'audit_events is append-only'" in sql
    assert "BEFORE UPDATE OR DELETE" in sql


def test_notice_requires_good_faith_statement(monkeypatch) -> None:
    monkeypatch.setattr(audit_logger, "append_event", lambda *args, **kwargs: {})
    monkeypatch.setattr(
        rights_registry,
        "validate_authority_reference",
        lambda *args, **kwargs: {"status": "PASS", "reason": "ok"},
    )

    payload = {
        "notice_id": "notice-123",
        "claim_type": "copyright_infringement",
        "copyrighted_works": ["Example Work"],
        "infringing_locations": ["https://example.com/infringe"],
        "evidence_package": {"state": "locked", "lock_hash": "abc"},
        "provider_routing": {
            "provider_id": "provider-test",
            "adapter_id": "adapter_stub_v1",
            "resolution_status": "provider_confirmed",
        },
        "statements": {"accuracy_and_authority_under_penalty_of_perjury": True},
        "legal_assertions": {
            "standing_basis": "Client holds exclusive rights.",
            "good_faith_checklist": [
                {"item": "authority_confirmed", "confirmed": True},
                {"item": "evidence_reviewed", "confirmed": True},
                {"item": "fair_use_considered", "confirmed": True},
            ],
            "fair_use_risk_flag": False,
            "fair_use_override": None,
        },
        "client_id": "client-001",
        "work_id": "work-001",
        "authority_id": "authority-001",
    }

    with pytest.raises(ValueError, match="good_faith_belief"):
        notice_builder.build_canonical_notice(payload)
