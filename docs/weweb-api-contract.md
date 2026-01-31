# WeWeb API Contract v1 (TECHLAW Module 01)

This document reflects the **actual** Flask HTTP API implemented in:
- `app/http_api.py` (routes)
- `app/auth/api_keys.py` (API key auth)
- `engine/techlaw.py` + `db/schema/0002_detection_normalization.sql` + `db/schema/0003_techlaw_slice1.sql` (data shapes)

It is the source of truth for the WeWeb frontend integration.

## Base URL

- Local default: `http://localhost:5000`
- Production: your deployed Flask HTTP server

## Authentication (Required)

All `/api/*` endpoints require an API key.

**Header (required):**

```
Authorization: Bearer <RAW_API_KEY>
```

Notes:
- API keys are stored as SHA-256 hashes in `api_keys.key_hash`.
- The API key resolves `org_id` and `actor_id` via `api_keys.actor_id`.
- Missing/invalid keys return `401`.

Example:

```
curl -H "Authorization: Bearer <raw_api_key>" \
  http://localhost:5000/api/detections
```

## CORS

CORS headers are set by the API.

- Allowed methods: `GET, POST, PATCH, OPTIONS`
- Allowed headers: `Authorization, Content-Type`
- Allowed origins: configured via `CORS_ALLOW_ORIGINS` (default: `*`)

## Error Codes + Shapes

- `400` invalid input or missing required field
- `401` missing/invalid API key
- `403` insufficient API key scope (not used by default)
- `404` entity not found (org-scoped)
- `422` confidence out of bounds
- `500` server error / TechLaw unavailable

Error payloads are generally:

```json
{"error":"message"}
```

Some parameter validations include a `field` key, e.g.:

```json
{"error":"client_id is required","field":"client_id"}
```

## Data Shapes (DB-backed)

These are the canonical fields returned by the API (all timestamps are ISO-8601 strings).

### detection_event

```
{
  "id": "uuid",
  "org_id": "uuid",
  "matter_id": "uuid|null",
  "source_type": "string",
  "source_locator": "string",
  "detected_at": "timestamp",
  "state": "new|triaged|confirmed|false_positive|ignored",
  "created_at": "timestamp",
  "created_by_actor_id": "uuid",
  "notes": "string|null"
}
```

### detection_artifact

```
{
  "id": "uuid",
  "org_id": "uuid",
  "detection_event_id": "uuid",
  "artifact_type": "string",
  "uri": "string",
  "hash": "string|null",
  "captured_at": "timestamp",
  "metadata": {"any": "json"},
  "created_at": "timestamp",
  "created_by_actor_id": "uuid"
}
```

### match

```
{
  "id": "uuid",
  "org_id": "uuid",
  "detection_event_id": "uuid",
  "work_id": "uuid",
  "pair_id": "string",
  "confidence": 0.0,
  "method": "string",
  "decision_state": "pending|accepted|rejected",
  "decided_by_actor_id": "uuid|null",
  "decided_at": "timestamp|null",
  "rationale": "string|null",
  "created_at": "timestamp",
  "created_by_actor_id": "uuid"
}
```

### case_event

```
{
  "id": "uuid",
  "org_id": "uuid",
  "matter_id": "uuid|null",
  "entity_type": "detection_event|match",
  "entity_id": "uuid",
  "event_type": "string",
  "payload_json": {"any": "json"},
  "actor_id": "uuid",
  "created_at": "timestamp"
}
```

## Endpoints (Implemented)

### Health

**GET `/health`** (no auth required)

Response:
```json
{"status":"ok"}
```

### API Bootstrap

**GET `/api/me`**

Headers: `Authorization`

Response:
```json
{
  "org_id": "uuid",
  "actor_id": "uuid",
  "roles": [
    {"role":"string","scope_type":"string|null","scope_id":"uuid|null"}
  ]
}
```

### Clients

**GET `/api/clients`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {"id":"uuid","org_id":"uuid","name":"string","created_at":"timestamp"}
  ],
  "meta": {"limit":200}
}
```

### Matters

**GET `/api/matters?client_id=<uuid>`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {"id":"uuid","client_id":"uuid","title":"string","status":"string","created_at":"timestamp"}
  ],
  "meta": {"limit":200}
}
```

### Notices

**GET `/api/notices?matter_id=<uuid>`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {"id":"uuid","matter_id":"uuid","provider_id":"uuid","status":"string","created_at":"timestamp"}
  ],
  "meta": {"limit":200}
}
```

### Detections

**GET `/api/detections`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "matter_id":"uuid|null",
      "source_type":"string",
      "source_locator":"string",
      "detected_at":"timestamp",
      "state":"new|triaged|confirmed|false_positive|ignored",
      "created_at":"timestamp",
      "created_by_actor_id":"uuid",
      "notes":"string|null"
    }
  ],
  "meta": {"limit":200}
}
```

Notes:
- No query filters are implemented yet (state/source/date filters must be client-side).

**POST `/api/detections`**

Headers: `Authorization`, `Content-Type: application/json`

Request:
```json
{
  "source_type":"string",
  "source_locator":"string",
  "matter_id":"uuid|null",
  "notes":"string|null",
  "detected_at":"timestamp|null"
}
```

Response: detection_event row (same fields as above) - Status `201`

**GET `/api/detections/<id>`**

Headers: `Authorization`

Response: detection_event row

**PATCH `/api/detections/<id>/state`**

Headers: `Authorization`, `Content-Type: application/json`

Request:
```json
{
  "state":"new|triaged|confirmed|false_positive|ignored",
  "reason":"string|null"
}
```

Response: updated detection_event row

### Matches

**GET `/api/matches?detection_id=<uuid>`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "detection_event_id":"uuid",
      "work_id":"uuid",
      "pair_id":"string",
      "confidence":0.0,
      "method":"string",
      "decision_state":"pending|accepted|rejected",
      "decided_by_actor_id":"uuid|null",
      "decided_at":"timestamp|null",
      "rationale":"string|null",
      "created_at":"timestamp",
      "created_by_actor_id":"uuid"
    }
  ],
  "meta": {"limit":200}
}
```

Notes:
- `detection_id` is required.
- Optional `limit` query param (capped at 200).

**POST `/api/matches`**

Headers: `Authorization`, `Content-Type: application/json`

Request:
```json
{
  "detection_event_id":"uuid",
  "work_id":"uuid",
  "pair_id":"string|null",
  "confidence":0.0,
  "method":"string",
  "rationale":"string|null"
}
```

Notes:
- `pair_id` is optional; if omitted, the API generates `pair-<uuid>`.
- `work_id` must be a UUID.
- `confidence` must be in `[0, 1]`.

Response: match row (see shape above) - Status `201`

**PATCH `/api/matches/<id>/decision`**

Headers: `Authorization`, `Content-Type: application/json`

Request:
```json
{
  "decision_state":"pending|accepted|rejected",
  "rationale":"string|null"
}
```

Response: updated match row

### Detection Artifacts

**GET `/api/detections/<id>/artifacts`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "detection_event_id":"uuid",
      "artifact_type":"string",
      "uri":"string",
      "hash":"string|null",
      "captured_at":"timestamp",
      "metadata":{"any":"json"},
      "created_at":"timestamp",
      "created_by_actor_id":"uuid"
    }
  ],
  "meta": {"limit":200}
}
```

Notes:
- Optional `limit` query param (capped at 200).

### Case Events (Audit Timeline)

**GET `/api/case-events?entity_type=<detection_event|match>&entity_id=<uuid>`**

Headers: `Authorization`

Response:
```json
{
  "data": [
    {
      "id":"uuid",
      "org_id":"uuid",
      "matter_id":"uuid|null",
      "entity_type":"detection_event|match",
      "entity_id":"uuid",
      "event_type":"string",
      "payload_json":{"any":"json"},
      "actor_id":"uuid",
      "created_at":"timestamp"
    }
  ],
  "meta": {"limit":200}
}
```

Notes:
- `entity_type` and `entity_id` are required.
- Optional `limit` query param (default 200, capped at 500).

## Notes

- All list endpoints enforce org scoping using the API key's org.

## Runtime Requirements

The API requires a reachable Postgres DSN in `DATABASE_URL` and the schema
applied from `db/schema/0001_init.sql` through `0004_api_keys.sql`.

If `DATABASE_URL` is missing/unreachable, `/api/*` endpoints will fail; only
`/health` remains usable.
