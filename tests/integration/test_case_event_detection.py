"""Integration tests ensuring detection lifecycle emits case_event records."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict

from engine import techlaw

from tests.integration import TechLawIntegrationTestCase


def _parse_payload(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    return json.loads(payload)


class TestCaseEventDetection(TechLawIntegrationTestCase):
    def test_detection_create_and_artifact_emit_events(self) -> None:
        ctx = self._new_context(actor_prefix="actor-detect", org_prefix="org-detect")
        detection = techlaw.create_detection_event(
            ctx,
            source_type="case-event-detection",
            source_locator=f"https://example.com/detect/{uuid.uuid4()}",
            notes="creation test",
        )
        self.assertEqual(detection.get("org_id"), str(ctx.org_id))
        self.assertEqual(detection.get("created_by_actor_id"), str(ctx.actor_id))
        db_detection = self._fetch_detection_event(detection["id"])
        self.assertIsNotNone(db_detection)
        self.assertEqual(db_detection["org_id"], str(ctx.org_id))
        self.assertEqual(db_detection["created_by_actor_id"], str(ctx.actor_id))
        org_id = str(ctx.org_id)
        events = self._fetch_case_events(org_id, "detection_event", detection["id"])
        self.assertTrue(events)
        created = [event for event in events if event["event_type"] == "detection.created"]
        self.assertTrue(created)
        self.assertEqual(created[-1]["actor_id"], str(ctx.actor_id))

        techlaw.add_detection_artifact(
            ctx,
            detection_event_id=detection["id"],
            artifact_type="snapshot",
            uri="https://example.com/snapshot",
        )
        artifacts = self._fetch_detection_artifacts(detection["id"])
        self.assertTrue(artifacts)
        self.assertEqual(artifacts[-1]["org_id"], str(ctx.org_id))
        self.assertEqual(artifacts[-1]["created_by_actor_id"], str(ctx.actor_id))
        events = self._fetch_case_events(org_id, "detection_event", detection["id"])
        artifact = [event for event in events if event["event_type"] == "detection.artifact_added"]
        self.assertTrue(artifact)
        self.assertEqual(artifact[-1]["actor_id"], str(ctx.actor_id))
        payload = _parse_payload(artifact[-1]["payload_json"])
        self.assertEqual(payload["artifact_type"], "snapshot")

    def test_detection_state_change_payload_includes_from_and_to(self) -> None:
        ctx = self._new_context(actor_prefix="actor-detect", org_prefix="org-detect-state")
        detection = techlaw.create_detection_event(
            ctx,
            source_type="case-event-detection",
            source_locator=f"https://example.com/state/{uuid.uuid4()}",
        )
        techlaw.change_detection_state(
            ctx, detection["id"], "triaged", reason="state transition test"
        )
        org_id = str(ctx.org_id)
        events = self._fetch_case_events(org_id, "detection_event", detection["id"])
        state_events = [event for event in events if event["event_type"] == "detection.state_changed"]
        self.assertTrue(state_events)
        self.assertEqual(state_events[-1]["actor_id"], str(ctx.actor_id))
        payload = _parse_payload(state_events[-1]["payload_json"])
        self.assertEqual(payload.get("from"), "new")
        self.assertEqual(payload.get("to"), "triaged")
