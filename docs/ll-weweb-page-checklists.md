# LL WeWeb Page Checklists — Module 01

Each checklist item must be satisfied before the page is considered done.

---

## /settings — Settings

- API Base URL input persists to secure storage `apiBaseUrl`
- API Key input persists to secure storage `apiKey`
- “Test Connection” calls GET `/api/me`
- On success → navigates to `/detections`
- On 401/403 → shows “Invalid API key”
- No API key stored in page source or hardcoded

---

## /detections — Detections List

- GET `/api/detections` runs on load
- Client-side filters (state, source_type, search text) work
- Table columns show detected_at, source_type, source_locator, state badge
- Row click navigates to `/detections/:id`
- Create Detection CTA navigates to `/detections/new`
- 401/403 redirects to `/settings`
- 404 shows “Not found or not authorized”

---

## /detections/new — Create Detection

- Form validates required fields
- POST `/api/detections` sends correct payload
- On success → navigates to `/detections/:id`
- 400/422 shows inline validation
- No hardcoded API key

---

## /detections/:id — Detection Detail

- GET `/api/detections/:id` runs on load
- Header shows state badge + detected_at + source_locator link
- State change buttons open modal with required rationale
- PATCH `/api/detections/:id/state` sends `{ state, reason }`
- On success: refresh detail + toast “State updated and recorded”

**Matches**
- Match list loads via GET `/api/matches?detection_id=:id`
- Matches persist across refresh (server-backed)
- Match create form requires detection_event_id, work_id, confidence, method
- POST `/api/matches` submits with confidence in 0..1
- Accept/Reject decision opens modal with required rationale
- PATCH `/api/matches/:id/decision` refreshes list

**Artifacts & Audit**
- Artifacts list loads via GET `/api/detections/:id/artifacts` and renders artifact URIs
- Audit timeline loads via GET `/api/case-events?entity_type=detection_event&entity_id=:id` in ascending created_at order
- Audit timeline uses default `limit=200` and supports max `limit=500`
- Invalid params show friendly 400/422 errors

**Errors**
- 401/403 redirects to `/settings`
- 404 shows “Not found or not authorized”
- 500/network shows retry banner
