"""HTTP integration coverage for TechLaw REST + API key enforcement."""

from __future__ import annotations

import importlib.util
import json
import uuid
import unittest
from typing import Any, Dict

from app.http_api import create_http_app
from engine import techlaw
from tests.fixtures import make_org_actor_apikey
from tests.integration import TechLawIntegrationTestCase

FLASK_AVAILABLE = importlib.util.find_spec("flask") is not None


def _parse_payload(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    return json.loads(payload)


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is required for HTTP integration tests")
class TestTechLawHttpApi(TechLawIntegrationTestCase):
    def _client(self):
        app = create_http_app()
        app.testing = True
        return app.test_client()

    @staticmethod
    def _auth_headers(api_key: str) -> Dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"}

    def test_auth_enforced(self) -> None:
        with self._client() as client:
            response = client.get("/api/detections")
            self.assertIn(response.status_code, (401, 403))

            response = client.get(
                "/api/detections", headers=self._auth_headers("invalid-key")
            )
            self.assertIn(response.status_code, (401, 403))

    def test_detection_flow_emits_case_events(self) -> None:
        org_id, actor_id, api_key = make_org_actor_apikey()
        source_locator = f"https://example.com/http/{uuid.uuid4()}"

        with self._client() as client:
            create_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-test",
                    "source_locator": source_locator,
                    "notes": "http detection",
                },
                headers=self._auth_headers(api_key),
            )

        self.assertEqual(create_response.status_code, 201)
        detection_id = create_response.json["id"]

        events = self._fetch_case_events(org_id, "detection_event", detection_id)
        created = [event for event in events if event["event_type"] == "detection.created"]
        self.assertTrue(created)
        self.assertEqual(str(created[-1]["actor_id"]), actor_id)

        with self._client() as client:
            state_response = client.patch(
                f"/api/detections/{detection_id}/state",
                json={"state": "triaged"},
                headers=self._auth_headers(api_key),
            )

        self.assertIn(state_response.status_code, (200, 204))
        events = self._fetch_case_events(org_id, "detection_event", detection_id)
        state_events = [
            event for event in events if event["event_type"] == "detection.state_changed"
        ]
        self.assertTrue(state_events)
        self.assertEqual(str(state_events[-1]["actor_id"]), actor_id)
        payload = _parse_payload(state_events[-1]["payload_json"])
        self.assertEqual(payload.get("from"), "new")
        self.assertEqual(payload.get("to"), "triaged")

    def test_match_flow_emits_case_events(self) -> None:
        org_id, actor_id, api_key = make_org_actor_apikey()
        work_id = self._insert_work(org_id)
        source_locator = f"https://example.com/http/{uuid.uuid4()}"

        with self._client() as client:
            detection_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-match",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(detection_response.status_code, 201)
            detection_id = detection_response.json["id"]

            pair_id = f"http-pair-{uuid.uuid4()}"
            match_response = client.post(
                "/api/matches",
                json={
                    "detection_event_id": detection_id,
                    "work_id": work_id,
                    "pair_id": pair_id,
                    "confidence": 0.4,
                    "method": "integration",
                },
                headers=self._auth_headers(api_key),
            )

        self.assertEqual(match_response.status_code, 201)
        match_id = match_response.json["id"]

        events = self._fetch_case_events(org_id, "match", match_id)
        created = [event for event in events if event["event_type"] == "match.created"]
        self.assertTrue(created)
        self.assertEqual(str(created[-1]["actor_id"]), actor_id)

        with self._client() as client:
            decision_response = client.patch(
                f"/api/matches/{match_id}/decision",
                json={"decision_state": "accepted", "rationale": "http decision"},
                headers=self._auth_headers(api_key),
            )

        self.assertIn(decision_response.status_code, (200, 204))
        events = self._fetch_case_events(org_id, "match", match_id)
        recorded = [
            event for event in events if event["event_type"] == "match.decision_recorded"
        ]
        self.assertTrue(recorded)
        self.assertEqual(str(recorded[-1]["actor_id"]), actor_id)

        db_match = self._fetch_match(match_id)
        self.assertIsNotNone(db_match)
        self.assertEqual(db_match["decision_state"], "accepted")
        self.assertEqual(str(db_match["decided_by_actor_id"]), actor_id)
        self.assertIsNotNone(db_match["decided_at"])

    def test_tenant_isolation_over_http(self) -> None:
        org_a, _, key_a = make_org_actor_apikey()
        org_b, _, key_b = make_org_actor_apikey()
        source_locator = f"https://example.com/tenant/{uuid.uuid4()}"

        with self._client() as client:
            create_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-tenant",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(key_a),
            )
            self.assertEqual(create_response.status_code, 201)
            detection_id = create_response.json["id"]

        with self._client() as client:
            cross_get = client.get(
                f"/api/detections/{detection_id}", headers=self._auth_headers(key_b)
            )
            self.assertIn(cross_get.status_code, (403, 404))

            cross_patch = client.patch(
                f"/api/detections/{detection_id}/state",
                json={"state": "triaged"},
                headers=self._auth_headers(key_b),
            )
            self.assertIn(cross_patch.status_code, (403, 404))

        events = self._fetch_case_events(org_a, "detection_event", detection_id)
        self.assertTrue(events)
        other_events = self._fetch_case_events(org_b, "detection_event", detection_id)
        self.assertEqual(other_events, [])

    def test_confidence_bounds_rejected(self) -> None:
        org_id, _, api_key = make_org_actor_apikey()
        work_id = self._insert_work(org_id)
        source_locator = f"https://example.com/conf/{uuid.uuid4()}"

        with self._client() as client:
            detection_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-confidence",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(detection_response.status_code, 201)
            detection_id = detection_response.json["id"]

            for invalid_value in (-0.1, 1.2):
                pair_id = f"http-invalid-{uuid.uuid4()}"
                response = client.post(
                    "/api/matches",
                    json={
                        "detection_event_id": detection_id,
                        "work_id": work_id,
                        "pair_id": pair_id,
                        "confidence": invalid_value,
                        "method": "integration",
                    },
                    headers=self._auth_headers(api_key),
                )
                self.assertIn(response.status_code, (400, 422))

    def test_me_endpoint_returns_org_actor_roles(self) -> None:
        org_id, actor_id, api_key = make_org_actor_apikey()
        with self._client() as client:
            response = client.get("/api/me", headers=self._auth_headers(api_key))

        self.assertEqual(response.status_code, 200)
        payload = response.json
        self.assertEqual(payload["org_id"], org_id)
        self.assertEqual(payload["actor_id"], actor_id)
        self.assertEqual(payload["roles"], [])

    def test_match_list_scoped_to_org(self) -> None:
        org_a, _, key_a = make_org_actor_apikey()
        org_b, _, key_b = make_org_actor_apikey()
        work_id = self._insert_work(org_a)
        source_locator = f"https://example.com/matches/{uuid.uuid4()}"

        with self._client() as client:
            detection_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-list",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(key_a),
            )
            self.assertEqual(detection_response.status_code, 201)
            detection_id = detection_response.json["id"]

            match_response = client.post(
                "/api/matches",
                json={
                    "detection_event_id": detection_id,
                    "work_id": work_id,
                    "pair_id": f"http-list-{uuid.uuid4()}",
                    "confidence": 0.7,
                    "method": "integration",
                },
                headers=self._auth_headers(key_a),
            )
            self.assertEqual(match_response.status_code, 201)

            list_response = client.get(
                f"/api/matches?detection_id={detection_id}",
                headers=self._auth_headers(key_a),
            )

        self.assertEqual(list_response.status_code, 200)
        payload = list_response.json
        self.assertEqual(len(payload["data"]), 1)
        self.assertEqual(payload["data"][0]["detection_event_id"], detection_id)

        with self._client() as client:
            cross_list = client.get(
                f"/api/matches?detection_id={detection_id}",
                headers=self._auth_headers(key_b),
            )

        self.assertIn(cross_list.status_code, (403, 404))

    def test_artifacts_list_scoped_to_org(self) -> None:
        org_a, actor_a, key_a = make_org_actor_apikey()
        org_b, _, key_b = make_org_actor_apikey()
        source_locator = f"https://example.com/artifacts/{uuid.uuid4()}"

        with self._client() as client:
            detection_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-artifact",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(key_a),
            )
            self.assertEqual(detection_response.status_code, 201)
            detection_id = detection_response.json["id"]

        ctx = techlaw.build_context(
            actor_id=actor_a,
            org_id=org_a,
            actor_type="human",
            actor_display_name=actor_a,
        )
        self.assertIsNotNone(ctx)
        techlaw.add_detection_artifact(
            ctx,
            detection_event_id=detection_id,
            artifact_type="screenshot",
            uri="https://example.com/artifact.png",
            hash="sha256:abc123",
            metadata={"source": "integration"},
        )

        with self._client() as client:
            artifact_response = client.get(
                f"/api/detections/{detection_id}/artifacts",
                headers=self._auth_headers(key_a),
            )

        self.assertEqual(artifact_response.status_code, 200)
        payload = artifact_response.json
        self.assertEqual(len(payload["data"]), 1)
        self.assertEqual(payload["data"][0]["detection_event_id"], detection_id)

        with self._client() as client:
            cross_response = client.get(
                f"/api/detections/{detection_id}/artifacts",
                headers=self._auth_headers(key_b),
            )

        self.assertIn(cross_response.status_code, (403, 404))

    def test_case_events_list_over_http(self) -> None:
        org_id, actor_id, api_key = make_org_actor_apikey()
        work_id = self._insert_work(org_id)
        source_locator = f"https://example.com/events/{uuid.uuid4()}"

        with self._client() as client:
            detection_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-events",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(detection_response.status_code, 201)
            detection_id = detection_response.json["id"]

            state_response = client.patch(
                f"/api/detections/{detection_id}/state",
                json={"state": "triaged"},
                headers=self._auth_headers(api_key),
            )
            self.assertIn(state_response.status_code, (200, 204))

            match_response = client.post(
                "/api/matches",
                json={
                    "detection_event_id": detection_id,
                    "work_id": work_id,
                    "pair_id": f"http-events-{uuid.uuid4()}",
                    "confidence": 0.5,
                    "method": "integration",
                },
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(match_response.status_code, 201)
            match_id = match_response.json["id"]

            decision_response = client.patch(
                f"/api/matches/{match_id}/decision",
                json={"decision_state": "accepted", "rationale": "http timeline"},
                headers=self._auth_headers(api_key),
            )
            self.assertIn(decision_response.status_code, (200, 204))

            detection_events = client.get(
                f"/api/case-events?entity_type=detection_event&entity_id={detection_id}",
                headers=self._auth_headers(api_key),
            )
            match_events = client.get(
                f"/api/case-events?entity_type=match&entity_id={match_id}",
                headers=self._auth_headers(api_key),
            )

        self.assertEqual(detection_events.status_code, 200)
        detection_payload = detection_events.json
        event_types = [row["event_type"] for row in detection_payload["data"]]
        self.assertIn("detection.created", event_types)
        self.assertIn("detection.state_changed", event_types)

        self.assertEqual(match_events.status_code, 200)
        match_payload = match_events.json
        match_event_types = [row["event_type"] for row in match_payload["data"]]
        self.assertIn("match.created", match_event_types)
        self.assertIn("match.decision_recorded", match_event_types)

    def test_match_list_validation(self) -> None:
        _, _, api_key = make_org_actor_apikey()
        with self._client() as client:
            missing = client.get("/api/matches", headers=self._auth_headers(api_key))
            self.assertEqual(missing.status_code, 400)

            invalid = client.get(
                "/api/matches?detection_id=not-a-uuid",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(invalid.status_code, 400)

    def test_artifacts_list_validation(self) -> None:
        _, _, api_key = make_org_actor_apikey()
        with self._client() as client:
            invalid = client.get(
                "/api/detections/not-a-uuid/artifacts",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(invalid.status_code, 400)

    def test_case_events_validation_and_limit(self) -> None:
        org_id, _, api_key = make_org_actor_apikey()
        source_locator = f"https://example.com/limit/{uuid.uuid4()}"

        with self._client() as client:
            detection_response = client.post(
                "/api/detections",
                json={
                    "source_type": "http-limit",
                    "source_locator": source_locator,
                },
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(detection_response.status_code, 201)
            detection_id = detection_response.json["id"]

            missing_type = client.get(
                f"/api/case-events?entity_id={detection_id}",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(missing_type.status_code, 400)

            invalid_type = client.get(
                f"/api/case-events?entity_type=invalid&entity_id={detection_id}",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(invalid_type.status_code, 400)

            invalid_id = client.get(
                "/api/case-events?entity_type=detection_event&entity_id=not-a-uuid",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(invalid_id.status_code, 400)

            default_limit = client.get(
                f"/api/case-events?entity_type=detection_event&entity_id={detection_id}",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(default_limit.status_code, 200)

            limited = client.get(
                f"/api/case-events?entity_type=detection_event&entity_id={detection_id}&limit=1000",
                headers=self._auth_headers(api_key),
            )
            self.assertEqual(limited.status_code, 200)

        self.assertEqual(default_limit.json["meta"]["limit"], 200)
        self.assertEqual(limited.json["meta"]["limit"], 500)
