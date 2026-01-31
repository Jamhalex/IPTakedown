# WeWeb Request Templates — TECHLAW Module 01

These are copy/paste‑ready REST request templates for WeWeb. They match the **actual** backend implementation.

> Required header: `Authorization: Bearer <RAW_API_KEY>`

All requests should include:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json`

## 1) List Detections

**GET** `{{apiBaseUrl}}/api/detections`

Headers:
```
Authorization: Bearer {{apiKey}}
Content-Type: application/json
```

Success (200):
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "matter_id":"uuid|null",
      "source_type":"string",
      "source_locator":"string",
      "detected_at":"2025-01-01T12:00:00Z",
      "state":"new",
      "created_at":"2025-01-01T12:00:00Z",
      "created_by_actor_id":"uuid",
      "notes":"string|null"
    }
  ],
  "meta": {"limit":200}
}
```

Errors:
- 401: `{"error":"Missing API key"}` or `{"error":"Invalid API key"}`
- 500: `{"error":"TechLaw is unavailable"}`

## 2) Get Detection Detail

**GET** `{{apiBaseUrl}}/api/detections/{{route.params.id}}`

Headers: same as above

Success (200): detection_event row (see above)

Errors:
- 404: `{"error":"detection_event not found"}`

## 3) Create Detection

**POST** `{{apiBaseUrl}}/api/detections`

Headers: same as above

Body:
```json
{
  "source_type": "http",
  "source_locator": "https://example.com/path",
  "matter_id": null,
  "notes": "found by analyst",
  "detected_at": "2025-01-01T12:00:00Z"
}
```

Success (201): detection_event row

Errors:
- 400: `{"error":"source_type and source_locator are required"}`

WeWeb binding notes:
- After success, route to `/detections/{{response.id}}`

## 4) Update Detection State

**PATCH** `{{apiBaseUrl}}/api/detections/{{route.params.id}}/state`

Headers: same as above

Body:
```json
{
  "state": "triaged",
  "reason": "manual review completed"
}
```

Success (200): updated detection_event row

Errors:
- 400: `{"error":"state is required"}` or `{"error":"state is invalid"}`
- 404: `{"error":"detection_event not found"}`

WeWeb binding notes:
- Require confirmation modal + rationale field
- On success, refresh detection detail data source

## 5) Create Match

**POST** `{{apiBaseUrl}}/api/matches`

Headers: same as above

Body:
```json
{
  "detection_event_id": "uuid",
  "work_id": "uuid",
  "pair_id": null,
  "confidence": 0.82,
  "method": "manual_review",
  "rationale": "visual match"
}
```

Success (201): match row

Errors:
- 400: `{"error":"detection_event_id, work_id, and method are required"}`
- 400: `{"error":"confidence must be a number"}`
- 422: `{"error":"confidence must be between 0 and 1"}`
- 404: `{"error":"detection_event not found"}`

WeWeb binding notes:
- Save `response.id` into `matchId` for decision step

## 6) List Matches for a Detection

**GET** `{{apiBaseUrl}}/api/matches?detection_id={{route.params.id}}`

Headers: same as above

Success (200):
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "detection_event_id":"uuid",
      "work_id":"uuid",
      "pair_id":"string",
      "confidence":0.72,
      "method":"integration",
      "decision_state":"pending",
      "decided_by_actor_id":"uuid|null",
      "decided_at":"timestamp|null",
      "rationale":"string|null",
      "created_at":"timestamp",
      "created_by_actor_id":"uuid"
    }
  ],
  "meta":{"limit":200}
}
```

Errors:
- 400: `{"error":"detection_id is required"}` or `{"error":"detection_id is invalid"}`
- 404: `{"error":"detection_event not found"}`

## 7) Record Match Decision

**PATCH** `{{apiBaseUrl}}/api/matches/{{matchId}}/decision`

Headers: same as above

Body:
```json
{
  "decision_state": "accepted",
  "rationale": "confirmed by analyst"
}
```

Success (200): updated match row

Errors:
- 400: `{"error":"decision_state is required"}`
- 404: `{"error":"match not found"}`

WeWeb binding notes:
- Require confirmation modal + rationale field
- On success, refresh the match display

## 8) Detection Artifacts

**GET** `{{apiBaseUrl}}/api/detections/{{route.params.id}}/artifacts`

Headers: same as above

Success (200):
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "detection_event_id":"uuid",
      "artifact_type":"screenshot",
      "uri":"https://example.com/artifact.png",
      "hash":"sha256:abc123",
      "captured_at":"2025-01-01T12:00:00Z",
      "metadata":{"source":"integration"},
      "created_at":"2025-01-01T12:00:00Z",
      "created_by_actor_id":"uuid"
    }
  ],
  "meta":{"limit":200}
}
```

## 9) Case Events (Audit Timeline)

**GET** `{{apiBaseUrl}}/api/case-events?entity_type=detection_event&entity_id={{route.params.id}}`

Headers: same as above

Success (200):
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "matter_id":"uuid|null",
      "entity_type":"detection_event",
      "entity_id":"uuid",
      "event_type":"detection.state_changed",
      "payload_json":{"from":"new","to":"triaged","reason":"reviewed"},
      "actor_id":"uuid",
      "created_at":"2025-01-01T12:00:00Z"
    }
  ],
  "meta":{"limit":200}
}
```

Notes:
- For match audit: `entity_type=match&entity_id={{matchId}}`
- Optional `limit` query param (default 200, capped at 500)
