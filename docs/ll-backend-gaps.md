# LL Backend Gaps — Status

The minimum endpoints required to unlock the LL UI are now **implemented**. Details below remain as reference for expected shapes and tenancy rules.

## 1) List Matches for a Detection

**Endpoint**
- `GET /api/matches?detection_event_id=<uuid>`

**Why needed**
- Allows the Detection Detail page to display match history across sessions.

**Expected response shape**
```json
{
  "data": [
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
  ],
  "meta": {"limit": 200}
}
```

**Tenancy enforcement**
- Filter by `org_id` from API key context and `detection_event_id`.
- Return 404 or empty list if not found or not authorized.

**UI impact once available**
- Replace “Session matches only” with full list.
- Enable decisions on any listed match.

---

## 2) Detection Artifacts

**Endpoint (option A)**
- `GET /api/detections/<id>/artifacts`

**Endpoint (option B)**
- Embed `artifacts` array in `GET /api/detections/<id>` response.

**Why needed**
- Shows the evidence artifacts tied to detection events.

**Expected response shape**
```json
{
  "data": [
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
  ]
}
```

**Tenancy enforcement**
- Must enforce org_id for detection and artifacts.

**UI impact once available**
- Replace artifacts placeholder with list + link previews.

---

## 3) Case Events (Audit Timeline)

**Endpoint**
- `GET /api/case-events?entity_type=<detection_event|match>&entity_id=<uuid>`

**Why needed**
- Displays the audit timeline required for legal defensibility.

**Expected response shape**
```json
{
  "data": [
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
  ]
}
```

**Tenancy enforcement**
- Filter by org_id from API key context and entity identifiers.

**UI impact once available**
- Replace “Audit not available” placeholder with timeline component.
