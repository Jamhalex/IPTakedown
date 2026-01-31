# LL WeWeb Detection Detail Wiring

This document defines the required bindings for the Detection Detail page so it is fully data-driven.

## Route Param

- `detectionId` = `route.params.id`

## Required Requests / Collections

All requests include:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json`

- `detectionDetail`
  - GET `{{apiBaseUrl}}/api/detections/{{detectionId}}`
- `artifactsList`
  - GET `{{apiBaseUrl}}/api/detections/{{detectionId}}/artifacts`
- `matchesList`
  - GET `{{apiBaseUrl}}/api/matches?detection_id={{detectionId}}`
- `caseEventsDetection`
  - GET `{{apiBaseUrl}}/api/case-events?entity_type=detection_event&entity_id={{detectionId}}&limit=200`
  - `limit` defaults to 200 and is capped at 500
- `caseEventsMatch` (optional, selected row)
  - GET `{{apiBaseUrl}}/api/case-events?entity_type=match&entity_id={{selectedMatchId}}&limit=200`

## UI Bindings

- Overview -> `detectionDetail`
- Artifacts -> `artifactsList`
- Matches -> `matchesList`
- Audit -> `caseEventsDetection` (+ optional per-match view via `caseEventsMatch`)

## Action Workflows + Refresh Rules

- PATCH detection state (`/api/detections/{{detectionId}}/state`)
  - Refresh `detectionDetail` + `caseEventsDetection`
- POST match (`/api/matches`)
  - Refresh `matchesList` + `caseEventsDetection`
- PATCH match decision (`/api/matches/{{matchId}}/decision`)
  - Refresh `matchesList` + `caseEventsDetection` + `caseEventsMatch` (if selected)

## Error Handling

- 401/403 -> redirect `/settings`
- 404 -> "Not found or not authorized"
- 400/422 -> inline validation
- 500 -> retry banner
