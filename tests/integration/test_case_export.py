"""Case export snapshot tests."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from engine import case_export
from tests.fixtures import _dsn, cleanup_db, ensure_schema


SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "case_export_snapshot.json"


def _hash_body(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def test_case_export_snapshot() -> None:
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")

    ensure_schema()
    cleanup_db()

    org_id = "00000000-0000-0000-0000-000000000001"
    lawyer_id = "00000000-0000-0000-0000-000000000002"
    staff_id = "00000000-0000-0000-0000-000000000003"
    client_id = "00000000-0000-0000-0000-000000000010"
    matter_id = "00000000-0000-0000-0000-000000000011"
    work_id = "00000000-0000-0000-0000-000000000012"
    case_id = "00000000-0000-0000-0000-000000000013"
    target_id = "00000000-0000-0000-0000-000000000014"
    evidence_id = "00000000-0000-0000-0000-000000000020"
    package_id = "00000000-0000-0000-0000-000000000021"
    notice_id = "00000000-0000-0000-0000-000000000030"
    notice_version_id = "00000000-0000-0000-0000-000000000031"
    legal_action_id = "00000000-0000-0000-0000-000000000040"
    sent_action_id = "00000000-0000-0000-0000-000000000042"
    approval_id = "00000000-0000-0000-0000-000000000041"
    review_decision_id = "00000000-0000-0000-0000-000000000050"
    counter_id = "00000000-0000-0000-0000-000000000060"
    deadline_id = "00000000-0000-0000-0000-000000000070"
    provider_id = "00000000-0000-0000-0000-000000000090"

    created_at = "2026-01-01T00:00:00Z"
    approved_at = "2026-01-02T00:00:00Z"
    sent_at = "2026-01-03T00:00:00Z"
    captured_at = "2026-01-01T12:00:00Z"
    received_at = "2026-01-04T00:00:00Z"
    deadline_due = "2026-01-20T00:00:00Z"

    notice_body = "Draft notice body text."
    notice_hash = _hash_body(notice_body)

    with psycopg2.connect(_dsn()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO orgs (id, name) VALUES (%s, %s)",
                (org_id, "org-export"),
            )
            cur.execute(
                """
                INSERT INTO actors (id, org_id, display_name, actor_type)
                VALUES (%s, %s, %s, %s)
                """,
                (lawyer_id, org_id, "Attorney A", "lawyer"),
            )
            cur.execute(
                """
                INSERT INTO actors (id, org_id, display_name, actor_type)
                VALUES (%s, %s, %s, %s)
                """,
                (staff_id, org_id, "Staff A", "staff"),
            )
            cur.execute(
                "INSERT INTO clients (id, org_id, name, status, created_at) VALUES (%s, %s, %s, %s, %s)",
                (client_id, org_id, "Example Client", "active", created_at),
            )
            cur.execute(
                """
                INSERT INTO matters (id, org_id, client_id, title, status, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (matter_id, org_id, client_id, "Matter A", "open", created_at),
            )
            cur.execute(
                """
                INSERT INTO works (id, org_id, matter_id, title, work_type, reference_url, usco_reg_no, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    work_id,
                    org_id,
                    matter_id,
                    "Work A",
                    "text",
                    "https://example.com/work",
                    "TX000000001",
                    created_at,
                ),
            )

            # --- IMPORTANT ORDERING FIX ---
            # cases.notice_id has a FK to notices.id, so notices must exist before inserting cases.

            cur.execute(
                """
                INSERT INTO providers (id, org_id, name, provider_type, status, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (provider_id, org_id, "Provider A", "platform", "active", created_at),
            )
            cur.execute(
                """
                INSERT INTO evidence_objects (
                  id, org_id, capture_type, object_key, sha256, size_bytes, mime_type,
                  captured_at, captured_by, state, locked_at, verified_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    evidence_id,
                    org_id,
                    "screenshot",
                    "evidence/object-1",
                    "deadbeef" * 8,
                    2048,
                    "image/png",
                    captured_at,
                    staff_id,
                    "locked",
                    captured_at,
                    None,
                ),
            )
            cur.execute(
                """
                INSERT INTO evidence_packages (
                  id, org_id, matter_id, created_by, created_at, state, locked_at, locked_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (package_id, org_id, matter_id, staff_id, created_at, "locked", created_at, staff_id),
            )
            cur.execute(
                """
                INSERT INTO evidence_package_items (package_id, evidence_id, created_at)
                VALUES (%s, %s, %s)
                """,
                (package_id, evidence_id, created_at),
            )
            cur.execute(
                """
                INSERT INTO notices (
                  id, org_id, matter_id, provider_id, evidence_package_id,
                  state, created_by, created_at, approved_by, approved_at, sent_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    notice_id,
                    org_id,
                    matter_id,
                    provider_id,
                    package_id,
                    "sent",
                    staff_id,
                    created_at,
                    lawyer_id,
                    approved_at,
                    sent_at,
                ),
            )
            cur.execute(
                """
                INSERT INTO notice_versions (
                  id, org_id, notice_id, version_no, body_text, body_sha256, created_by, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    notice_version_id,
                    org_id,
                    notice_id,
                    1,
                    notice_body,
                    notice_hash,
                    staff_id,
                    created_at,
                ),
            )

            # Now it's safe to insert the case referencing notice_id.
            cur.execute(
                """
                INSERT INTO cases (id, org_id, matter_id, notice_id, title, status, external_ref, created_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    case_id,
                    org_id,
                    matter_id,
                    notice_id,
                    "Case A",
                    "open",
                    "notice-ref-1",
                    staff_id,
                    created_at,
                ),
            )

            cur.execute(
                """
                INSERT INTO infringement_targets (id, org_id, target_type, locator, created_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    target_id,
                    org_id,
                    "url",
                    "https://example.com/infringe",
                    staff_id,
                    created_at,
                ),
            )
            cur.execute(
                """
                INSERT INTO case_targets (org_id, case_id, target_id, created_by, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (org_id, case_id, target_id, staff_id, created_at),
            )
            cur.execute(
                """
                INSERT INTO case_works (org_id, case_id, work_id, evidence_id, created_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (org_id, case_id, work_id, evidence_id, staff_id, created_at),
            )
            cur.execute(
                """
                INSERT INTO legal_actions (
                  id, org_id, case_id, action_type, subject_ref, payload_hash, created_by, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    legal_action_id,
                    org_id,
                    case_id,
                    "NOTICE_DRAFT",
                    notice_id,
                    notice_hash,
                    lawyer_id,
                    approved_at,
                ),
            )
            cur.execute(
                """
                INSERT INTO attorney_approvals (
                  id, legal_action_id, attorney_id, approved_at, approval_hash, note
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    approval_id,
                    legal_action_id,
                    lawyer_id,
                    approved_at,
                    notice_hash,
                    "approved",
                ),
            )
            cur.execute(
                """
                INSERT INTO legal_actions (
                  id, org_id, case_id, action_type, subject_ref, payload_hash, created_by, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    sent_action_id,
                    org_id,
                    case_id,
                    "NOTICE_SENT",
                    notice_id,
                    notice_hash,
                    lawyer_id,
                    sent_at,
                ),
            )
            cur.execute(
                """
                INSERT INTO review_decisions (
                  id, org_id, case_id, review_type, decision, rationale, reviewer_id, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    review_decision_id,
                    org_id,
                    case_id,
                    "GOOD_FAITH",
                    "APPROVE",
                    "Reviewed evidence and confirmed good faith.",
                    lawyer_id,
                    approved_at,
                ),
            )
            cur.execute(
                """
                INSERT INTO counter_notices (
                  id, org_id, notice_id, received_at, received_via, body_text,
                  restoration_deadline, status, handled_by, handled_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    counter_id,
                    org_id,
                    notice_id,
                    received_at,
                    "email",
                    "Counter notice body.",
                    "2026-01-18",
                    "accepted",
                    lawyer_id,
                    "2026-01-05T00:00:00Z",
                ),
            )
            cur.execute(
                """
                INSERT INTO deadlines (
                  id, org_id, counter_notice_id, notice_id, deadline_type, due_at,
                  status, warned_at, missed_at, created_by, created_at, updated_by, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    deadline_id,
                    org_id,
                    counter_id,
                    notice_id,
                    "REINSTATEMENT_10_14_BD",
                    deadline_due,
                    "open",
                    None,
                    None,
                    staff_id,
                    created_at,
                    staff_id,
                    created_at,
                ),
            )
            cur.execute(
                """
                INSERT INTO case_event (
                  org_id, matter_id, entity_type, entity_id, event_type, actor_id, created_at, payload_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    org_id,
                    matter_id,
                    "case",
                    case_id,
                    "case.created",
                    staff_id,
                    created_at,
                    json.dumps({"note": "created"}),
                ),
            )
            cur.execute(
                """
                INSERT INTO audit_events (
                  org_id, actor_id, occurred_at, entity_type, entity_id, action, before_state, after_state
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                """,
                (
                    org_id,
                    lawyer_id,
                    approved_at,
                    "notice",
                    notice_id,
                    "NOTICE_APPROVED",
                    json.dumps({}),
                    json.dumps({"state": "approved"}),
                ),
            )
        conn.commit()

    with patch.dict(os.environ, {"EXPORT_ENABLED": "true"}):
        payload = case_export.export_case_packet(case_id=case_id, org_id=org_id)

    packet = payload["packet"]
    serialized = json.dumps(packet, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    expected = SNAPSHOT_PATH.read_text(encoding="utf-8").strip()
    assert serialized == expected

