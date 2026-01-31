# LL WeWeb Bindings — Variables, Storage, Requests, Refresh Rules

This document lists the binding names and refresh rules used in the LL MVP build.

## Secure Storage Keys
- `apiKey` (string, required)
- `apiBaseUrl` (string, optional override)

## Global Variables
- `apiBaseUrl` = `secure.apiBaseUrl || Env.API_BASE_URL`
- `apiKey` = `secure.apiKey`

## Route Params + Local State Bindings
- `route.params.id` → `detectionId` (used in detection detail, matches, artifacts, audit)
- `selectedMatchId` (optional local state, set when a match card is selected)
- `matchId` (row/card id used for `MatchDecision` URL)

## Requests (Collections)

All requests must include headers:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json`

### TestConnection
- GET `{{apiBaseUrl}}/api/me`
- Use in Settings “Test Connection”

### DetectionsList
- GET `{{apiBaseUrl}}/api/detections`
- Run on `/detections` load
- UI uses: `data[]` (id, detected_at, source_type, source_locator, state)

### DetectionDetail
- GET `{{apiBaseUrl}}/api/detections/{{route.params.id}}`
- Run on `/detections/:id` load
- UI uses: `id`, `state`, `detected_at`, `source_locator`, `notes`

### DetectionCreate
- POST `{{apiBaseUrl}}/api/detections`
- Body: `{ source_type, source_locator, detected_at, notes }`

### DetectionStateUpdate
- PATCH `{{apiBaseUrl}}/api/detections/{{route.params.id}}/state`
- Body: `{ state, reason }`

### MatchCreate
- POST `{{apiBaseUrl}}/api/matches`
- Body: `{ detection_event_id, work_id, confidence, method, rationale }`
- Note: `work_id` is required UUID; backend rejects null.
- UI uses: response `id` to enable decisions

### MatchDecision
- PATCH `{{apiBaseUrl}}/api/matches/{{matchId}}/decision`
- Body: `{ decision_state, rationale }`
- UI uses: response `decision_state`, `rationale`

### matchesList
- GET `{{apiBaseUrl}}/api/matches?detection_id={{route.params.id}}`
- UI uses: `data[]` (id, confidence, method, decision_state, rationale, created_at)

### artifactsList
- GET `{{apiBaseUrl}}/api/detections/{{route.params.id}}/artifacts`
- UI uses: `data[]` (artifact_type, uri, captured_at, metadata)

### caseEventsDetection
- GET `{{apiBaseUrl}}/api/case-events?entity_type=detection_event&entity_id={{route.params.id}}`
- UI uses: `data[]` (event_type, payload_json, actor_id, created_at)

### caseEventsMatch (optional)
- GET `{{apiBaseUrl}}/api/case-events?entity_type=match&entity_id={{selectedMatchId}}`
- UI uses: `data[]` (event_type, payload_json, actor_id, created_at)

## Local Page State

### Detections List
- `filters`: state, source_type, searchText
- Apply filters client-side to `DetectionsList.data`

### Detection Detail
- No local match cache required (list is server-backed)
- Optional `selectedMatchId` to drive per-match audit timeline

## Refresh Rules

- On DetectionCreate success → navigate to `/detections/{{response.id}}`, then load `DetectionDetail` + `matchesList` + `artifactsList` + `caseEventsDetection`
- On DetectionStateUpdate success → refresh `DetectionDetail` + `caseEventsDetection`
- On MatchCreate success → refresh `matchesList` + `caseEventsDetection`
- On MatchDecision success → refresh `matchesList` + `caseEventsMatch` (if shown) + `caseEventsDetection`
- On `/detections/:id` load → run `DetectionDetail` + `matchesList` + `artifactsList` + `caseEventsDetection`
- On any 401/403 → clear local state and route to `/settings`

## Error Routing Rules

- 401/403 → redirect `/settings` + show “Not authorized”
- 404 → show “Not found or not authorized”
- 422 → show inline validation
- 500/network → show retry banner
