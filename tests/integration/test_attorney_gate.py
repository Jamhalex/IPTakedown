"""Attorney approval gate tests."""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

try:
    import psycopg2
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None  # type: ignore[assignment]

from engine import legal_actions
from tests.fixtures import cleanup_db, ensure_schema, _dsn


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            records.append(json.loads(line))
    return records


def _sample_notice(notice_id: str) -> dict:
    return {
        "notice_id": notice_id,
        "state": "approved",
        "claim_type": "copyright_infringement",
        "copyrighted_works": ["Work"],
        "infringing_locations": ["https://example.com/infringe"],
        "evidence_package": {
            "state": "locked",
            "lock_hash": "lock-1",
            "evidence_ids": [],
            "item_hashes": [],
        },
        "provider_routing": {
            "provider_id": "provider-1",
            "resolution_status": "provider_confirmed",
        },
        "statements": {
            "good_faith_belief": True,
            "accuracy_and_authority_under_penalty_of_perjury": True,
        },
        "matter_id": "matter-1",
        "client_id": "client-1",
        "work_id": "work-1",
        "authority_id": "authority-1",
    }


def test_attorney_gate_requires_approval_and_hash_match() -> None:
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")

    ensure_schema()

    org_id = str(uuid.uuid4())
    lawyer_id = str(uuid.uuid4())
    case_id = str(uuid.uuid4())
    notice_id = "notice-legal-1"
    notice = _sample_notice(notice_id)

    with psycopg2.connect(_dsn()) as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO orgs (id, name) VALUES (%s, %s)",
                    (org_id, f"org-{org_id[:8]}"),
                )
                cur.execute(
                    """
                    INSERT INTO actors (id, org_id, display_name, actor_type)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (lawyer_id, org_id, f"lawyer-{lawyer_id[:8]}", "lawyer"),
                )
                cur.execute(
                    """
                    INSERT INTO cases (id, org_id, external_ref, title, status)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (case_id, org_id, notice_id, "Case", "open"),
                )
            conn.commit()

            with tempfile.TemporaryDirectory() as tmpdir:
                base_dir = Path(tmpdir)
                audit_path = base_dir / "audit.log"

                with (
                    patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                    patch.dict(
                        os.environ,
                        {
                            "ATTORNEY_GATE_ENFORCED": "true",
                            "AUDIT_LOG_ENABLED": "true",
                        },
                    ),
                ):
                    legal_actions.ensure_notice_draft_action(
                        notice_id, notice, lawyer_id, base_dir=str(base_dir)
                    )

                    raised = False
                    try:
                        legal_actions.require_approval_for_notice_send(
                            notice_id, notice, lawyer_id, base_dir=str(base_dir)
                        )
                    except legal_actions.LegalActionError:
                        raised = True
                    assert raised, "Expected send to be blocked without approval"

                    correct_hash = legal_actions.compute_notice_payload_hash(notice)

                    bad_hash = correct_hash[:-1] + ("0" if correct_hash[-1] != "0" else "1")
                    raised = False
                    try:
                        legal_actions.create_attorney_approval(
                            legal_action_id=legal_actions.ensure_notice_draft_action(
                                notice_id, notice, lawyer_id, base_dir=str(base_dir)
                            )["id"],
                            attorney_id=lawyer_id,
                            approval_hash=bad_hash,
                            note="bad hash",
                            base_dir=str(base_dir),
                        )
                    except Exception:
                        raised = True
                    assert raised, "Expected approval_hash mismatch to raise"

                    draft = legal_actions.ensure_notice_draft_action(
                        notice_id, notice, lawyer_id, base_dir=str(base_dir)
                    )
                    legal_actions.create_attorney_approval(
                        legal_action_id=draft["id"],
                        attorney_id=lawyer_id,
                        approval_hash=correct_hash,
                        note="approved",
                        base_dir=str(base_dir),
                    )

                    guard = legal_actions.require_approval_for_notice_send(
                        notice_id, notice, lawyer_id, base_dir=str(base_dir)
                    )
                    assert guard.approval_id

                    legal_actions.record_notice_sent_action(
                        notice_id, notice, lawyer_id, base_dir=str(base_dir)
                    )

                events = _read_jsonl(audit_path)
                actions = {event.get("action") for event in events}
                assert "LEGAL_ACTION_CREATED" in actions
                assert "ATTORNEY_APPROVAL_RECORDED" in actions
        finally:
            cleanup_db(conn=conn)
