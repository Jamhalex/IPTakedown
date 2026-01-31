"""Integration tests for review decisions and authorization rules."""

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

from engine import review_decisions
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


def test_review_decision_auth_and_audit() -> None:
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required for integration tests")

    ensure_schema()

    org_id = str(uuid.uuid4())
    staff_id = str(uuid.uuid4())
    lawyer_id = str(uuid.uuid4())
    case_id = str(uuid.uuid4())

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
                    (staff_id, org_id, f"staff-{staff_id[:8]}", "staff"),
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
                    (case_id, org_id, "notice-1", "Case", "open"),
                )
            conn.commit()

            with tempfile.TemporaryDirectory() as tmpdir:
                base_dir = Path(tmpdir)
                audit_path = base_dir / "audit.log"
                audit_events_path = base_dir / "audit_events.jsonl"

                with (
                    patch("engine.audit_logger._audit_log_path", return_value=audit_path),
                    patch.dict(
                        os.environ,
                        {
                            "REVIEW_GATES_ENABLED": "true",
                            "REVIEW_STANDING_ALLOWED_ROLES": "lawyer,staff",
                            "AUDIT_LOG_ENABLED": "true",
                        },
                    ),
                ):
                    review_decisions.create_review_decision(
                        case_id=case_id,
                        review_type="STANDING",
                        decision="APPROVE",
                        rationale="Initial standing review.",
                        reviewer_id=staff_id,
                        base_dir=str(base_dir),
                    )

                    raised = False
                    try:
                        review_decisions.create_review_decision(
                            case_id=case_id,
                            review_type="FAIR_USE",
                            decision="APPROVE",
                            rationale="Analyst opinion.",
                            reviewer_id=staff_id,
                            base_dir=str(base_dir),
                        )
                    except review_decisions.ReviewDecisionError:
                        raised = True
                    assert raised, "Expected FAIR_USE to require attorney"

                    review_decisions.create_review_decision(
                        case_id=case_id,
                        review_type="FAIR_USE",
                        decision="APPROVE",
                        rationale="Attorney review.",
                        reviewer_id=lawyer_id,
                        base_dir=str(base_dir),
                    )

                events = _read_jsonl(audit_path)
                actions = {event.get("action") for event in events}
                assert "REVIEW_DECISION_RECORDED" in actions

                crud_events = _read_jsonl(audit_events_path)
                assert any(
                    event.get("entity_type") == "review_decision" for event in crud_events
                )

                rows = review_decisions.list_review_decisions(case_id)
                assert len(rows) >= 2
        finally:
            cleanup_db(conn=conn)
