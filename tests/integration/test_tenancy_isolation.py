"""Tenancy isolation invariants for the TechLaw normalization spine."""

from __future__ import annotations

import uuid

from engine import techlaw

from tests.integration import TechLawIntegrationTestCase


class TestTenancyIsolation(TechLawIntegrationTestCase):
    def test_cross_org_access_isolated(self) -> None:
        ctx_a = self._new_context(actor_prefix="actor-tenancy-a", org_prefix="org-tenancy-a")
        ctx_b = self._new_context(actor_prefix="actor-tenancy-b", org_prefix="org-tenancy-b")

        detection = techlaw.create_detection_event(
            ctx_a,
            source_type="tenancy-test",
            source_locator=f"https://example.com/tenancy/{uuid.uuid4()}",
            notes="org_a detection",
        )
        self.assertIsNotNone(detection)
        self.assertEqual(detection.get("org_id"), str(ctx_a.org_id))
        self.assertEqual(detection.get("created_by_actor_id"), str(ctx_a.actor_id))

        org_a_events = self._fetch_case_events(str(ctx_a.org_id), "detection_event", detection["id"])
        self.assertTrue(any(event["event_type"] == "detection.created" for event in org_a_events))

        self.assertIsNone(techlaw.get_detection_event(ctx_b, detection["id"]))
        org_b_events = self._fetch_case_events(str(ctx_b.org_id), "detection_event", detection["id"])
        self.assertEqual(org_b_events, [])

        work_id = self._insert_work(str(ctx_b.org_id))
        pair_id = f"cross-org-{uuid.uuid4()}"
        with self.assertRaises(techlaw.TechLawError):
            techlaw.create_match(
                ctx_b,
                detection_event_id=detection["id"],
                work_id=work_id,
                pair_id=pair_id,
                confidence=0.5,
                method="tenancy",
            )
