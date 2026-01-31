# LL Frontend Page Specs (WeWeb) — Module 01

These wireframe specs match the **actual backend** and include graceful degradation for missing endpoints.

---

## A) Settings — `/settings`

**Goal**: Securely store API key and set base URL; verify connectivity.

**Required data sources**
- GET `/api/me` (preferred test)
- GET `/health` (fallback test if `/api/me` fails)

**Layout sections**
1) **Connection Settings**
   - Input: API Base URL (optional override, stored securely)
   - Secure Input: API Key (stored in WeWeb Secure Storage)
2) **Connection Test**
   - Primary button: “Test Connection”
   - Result banner: success/error

**Actions**
- Primary: Test Connection
- Secondary: Clear stored API key

**Modals**
- None

**Loading / Empty / Error states**
- Loading: spinner on Test Connection
- Error: show error banner with status and message

**Degraded states**
- If `/api/me` returns 500, offer fallback “Test /health”

**Audit rule**
- Not an auditable action (no backend audit event).

---

## B) Detections List — `/detections`

**Goal**: Review detections; navigate to detail; create new detection.

**Required data sources**
- GET `/api/detections`

**Layout sections**
1) **Header**
   - Title: “Detections”
   - CTA: “Create Detection” → `/detections/new`
2) **Filters (client-side)**
   - State (dropdown)
   - Source type (dropdown or text filter)
   - Date range (local UI only; filters list)
3) **Table**
   - Columns: detected_at, source_type, source_locator (link), state badge
   - Match status column: optional (requires per-row match fetch; otherwise omit)

**Actions**
- Row click → `/detections/:id`

**Modals**
- None

**Loading / Empty / Error states**
- Loading: table skeleton
- Empty: “No detections found” + CTA
- Error:
  - 401/403/404 → “Not authorized”
  - 500/network → “Could not load detections”

**Degraded states**
- Filtering is local only; show helper text “Filters are client-side.”

**Audit rule**
- Viewing only; no audit action.

---

## C) Create Detection — `/detections/new`

**Goal**: Manually create a detection for testing or human discovery.

**Required data sources**
- POST `/api/detections`

**Layout sections**
1) **Form**
   - Source Type (required)
   - Source Locator (required)
   - Detected At (optional)
   - Notes (optional)
2) **Actions**
   - Primary: “Create Detection”
   - Secondary: “Cancel” → `/detections`

**Modals**
- None

**Loading / Empty / Error states**
- Loading: disable submit + spinner
- Error: inline validation + banner

**Degraded states**
- None

**Audit rule**
- Creation triggers backend case event “detection.created” (implicit).

---

## D) Detection Detail — `/detections/:id`

**Goal**: Review detection, make state decisions, create matches, and view the audit timeline.

**Required data sources**
- GET `/api/detections/:id`
- GET `/api/matches?detection_id=:id`
- GET `/api/detections/:id/artifacts`
- GET `/api/case-events?entity_type=detection_event&entity_id=:id`
- POST `/api/matches` (create match)
- PATCH `/api/detections/:id/state` (state change)
- PATCH `/api/matches/:id/decision`

**Layout sections**
1) **Header**
   - State badge
   - Source locator link
   - Detected at + source type
   - ID (copy button)

2) **Actions Panel**
   - Buttons: Mark Triaged / Confirmed / False Positive / Ignore
   - Each requires confirmation modal + rationale

3) **Overview**
   - Notes
   - Created at + actor id

4) **Matches**
   - List matches from GET `/api/matches?detection_id=:id`
   - Create Match form (POST /api/matches)
   - Each match card shows confidence, method, decision_state, rationale
   - Decision actions require match ID (available from list)

5) **Artifacts**
   - List artifacts from GET `/api/detections/:id/artifacts`

6) **Audit Timeline**
   - Timeline from GET `/api/case-events?entity_type=detection_event&entity_id=:id`
   - Optional per‑match timeline: GET `/api/case-events?entity_type=match&entity_id=:match_id`

**Actions**
- State change actions → PATCH `/api/detections/:id/state`
- Create match → POST `/api/matches`
- Record decision (if match ID known) → PATCH `/api/matches/:id/decision`

**Modals (required)**
- Confirm + required rationale for **all** state changes
- Confirm + required rationale for **all** match decisions

**Loading / Empty / Error states**
- Loading: skeleton for header + panels
- Error:
  - 404/403 → “Not authorized” + link to list
  - 500/network → “Could not load detection”

**Degraded states**
- No matches → show “No matches yet”
- No artifacts → show “No artifacts yet”
- No audit events → show “No audit events yet”

**Audit rule**
- Always show “Actor” and “Time” for state/decision changes returned from API.
- Show audit timeline using `/api/case-events` for detection and matches.

---

## E) Match Review (Embedded in Detection Detail)

**Goal**: Create matches and record decisions without leaving detection context.

**Required data sources**
- GET `/api/matches?detection_id=:id`
- POST `/api/matches`
- PATCH `/api/matches/:id/decision`

**Layout sections**
-- Create Match form
-- Match list (from API)
-- Decision controls per match card

**Degraded states**
- None (list is server-backed)

**Audit rule**
- Match creation and decision are recorded server-side and retrievable via `/api/case-events`.
