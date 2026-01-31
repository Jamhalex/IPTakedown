"""Integration coverage for TechLaw match logging and confidence constraints."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict

from engine import techlaw

from tests.integration import TechLawIntegrationTestCase

try:
    from psycopg2.errors import CheckViolation
except ImportError:  # pragma: no cover - psycopg2 optional during local unit runs
    CheckViolation = Exception


def _parse_payload(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    return json.loads(payload)


class TestCaseEventMatch(TechLawIntegrationTestCase):
    def test_match_creation_emits_case_event(self) -> None:
        ctx = self._new_context(actor_prefix="actor-match", org_prefix="org-match")
        org_id = str(ctx.org_id)
        detection = techlaw.create_detection_event(
            ctx,
            source_type="match-case-event",
            source_locator=f"https://example.com/match/{uuid.uuid4()}",
        )
        work_id = self._insert_work(org_id)
        pair_id = f"match-created-{uuid.uuid4()}"
        match_row = techlaw.create_match(
            ctx,
            detection_event_id=detection["id"],
            work_id=work_id,
            pair_id=pair_id,
            confidence=0.35,
            method="integration",
            rationale="case event test",
        )
        self.assertEqual(match_row.get("org_id"), str(ctx.org_id))
        self.assertEqual(match_row.get("created_by_actor_id"), str(ctx.actor_id))
        db_match = self._fetch_match(match_row["id"])
        self.assertIsNotNone(db_match)
        self.assertEqual(db_match["org_id"], str(ctx.org_id))
        self.assertEqual(db_match["created_by_actor_id"], str(ctx.actor_id))
        events = self._fetch_case_events(org_id, "match", match_row["id"])
        created = [event for event in events if event["event_type"] == "match.created"]
        self.assertTrue(created)
        self.assertEqual(created[-1]["actor_id"], str(ctx.actor_id))
        payload = _parse_payload(created[-1]["payload_json"])
        self.assertEqual(payload.get("pair_id"), pair_id)

    def test_match_decision_records_fields_and_case_event(self) -> None:
        ctx = self._new_context(actor_prefix="actor-match", org_prefix="org-match-decision")
        org_id = str(ctx.org_id)
        detection = techlaw.create_detection_event(
            ctx,
            source_type="match-decision",
            source_locator=f"https://example.com/match/{uuid.uuid4()}",
        )
        work_id = self._insert_work(org_id)
        pair_id = f"match-decision-{uuid.uuid4()}"
        match_row = techlaw.create_match(
            ctx,
            detection_event_id=detection["id"],
            work_id=work_id,
            pair_id=pair_id,
            confidence=0.5,
            method="integration",
            rationale="decision test",
        )
        techlaw.record_match_decision(
            ctx,
            pair_id=pair_id,
            decision_state="accepted",
            rationale="approved by test",
        )
        events = self._fetch_case_events(org_id, "match", match_row["id"])
        recorded = [event for event in events if event["event_type"] == "match.decision_recorded"]
        self.assertTrue(recorded)
        self.assertEqual(recorded[-1]["actor_id"], str(ctx.actor_id))
        payload = _parse_payload(recorded[-1]["payload_json"])
        self.assertEqual(payload.get("decision_state"), "accepted")
        self.assertEqual(payload.get("rationale"), "approved by test")

        updated = self._fetch_match(match_row["id"])
        self.assertIsNotNone(updated)
        self.assertEqual(updated["decision_state"], "accepted")
        self.assertEqual(updated["decided_by_actor_id"], str(ctx.actor_id))
        self.assertIsNotNone(updated["decided_at"])

    def test_confidence_bounds_enforced(self) -> None:
        ctx = self._new_context(actor_prefix="actor-match", org_prefix="org-match-confidence")
        org_id = str(ctx.org_id)
        detection = techlaw.create_detection_event(
            ctx,
            source_type="match-confidence",
            source_locator=f"https://example.com/conf/{uuid.uuid4()}",
        )
        work_id = self._insert_work(org_id)
        for invalid_value in (-0.1, 1.2):
            pair_id = f"match-invalid-{uuid.uuid4()}"
            with self.assertRaises(CheckViolation):
                techlaw.create_match(
                    ctx,
                    detection_event_id=detection["id"],
                    work_id=work_id,
                    pair_id=pair_id,
                    confidence=invalid_value,
                    method="integration",
                )
        for valid_value in (0.0, 1.0):
            pair_id = f"match-bound-{uuid.uuid4()}"
            row = techlaw.create_match(
                ctx,
                detection_event_id=detection["id"],
                work_id=work_id,
                pair_id=pair_id,
                confidence=valid_value,
                method="integration",
            )
            self.assertAlmostEqual(float(row["confidence"]), valid_value, places=5)
