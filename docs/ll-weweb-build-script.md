# LL WeWeb Build Script — Click-by-Click (Module 01)

This build script implements the LL frontend MVP in WeWeb using the **actual backend** contract.
Auth uses **Authorization: Bearer <RAW_API_KEY>** only. No hardcoded keys.

---

## Phase 0 — Global Setup

### 0.1 Create Environment Variable
1) Open **Project Settings → Environment Variables**.
2) Add `API_BASE_URL` (example: `http://localhost:5000`).

### 0.2 Create Secure Storage Keys
1) Open **App Settings → Secure Storage**.
2) Add key `apiKey` (string).
3) Add key `apiBaseUrl` (string, optional override).

### 0.3 Create Global Variables
1) Open **App Settings → Variables**.
2) Create `apiBaseUrl`:
   - Value: `secure.apiBaseUrl || Env.API_BASE_URL`
3) Create `apiKey`:
   - Value: `secure.apiKey`

### 0.4 Create Global Auth Gate Workflow
1) Open **Workflows → App**.
2) Add workflow **On App Load**:
   - If `apiKey` is empty → Navigate to `/settings`.

---

## Phase 1 — REST Requests (Data Sources)

Create these REST requests under **Data → Collections (REST)**. All requests must include:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json`

### 1.1 Test Connection
- Name: `TestConnection`
- Method: GET
- URL: `{{apiBaseUrl}}/api/me`
- Headers: Authorization, Content-Type

### 1.2 Detections List
- Name: `DetectionsList`
- Method: GET
- URL: `{{apiBaseUrl}}/api/detections`
- Headers: Authorization, Content-Type

### 1.3 Detection Detail
- Name: `DetectionDetail`
- Method: GET
- URL: `{{apiBaseUrl}}/api/detections/{{route.params.id}}`
- Headers: Authorization, Content-Type

### 1.4 Create Detection
- Name: `DetectionCreate`
- Method: POST
- URL: `{{apiBaseUrl}}/api/detections`
- Headers: Authorization, Content-Type
- Body: `{ source_type, source_locator, detected_at, notes }`

### 1.5 Update Detection State
- Name: `DetectionStateUpdate`
- Method: PATCH
- URL: `{{apiBaseUrl}}/api/detections/{{route.params.id}}/state`
- Headers: Authorization, Content-Type
- Body: `{ state, reason }`

### 1.6 Create Match
- Name: `MatchCreate`
- Method: POST
- URL: `{{apiBaseUrl}}/api/matches`
- Headers: Authorization, Content-Type
- Body: `{ detection_event_id, work_id, confidence, method, rationale }`

IMPORTANT:
- `work_id` is **required** and must be a UUID string (backend rejects null/empty).

### 1.7 Record Match Decision
- Name: `MatchDecision`
- Method: PATCH
- URL: `{{apiBaseUrl}}/api/matches/{{matchId}}/decision`
- Headers: Authorization, Content-Type
- Body: `{ decision_state, rationale }`

### 1.8 List Matches (by detection)
- Name: `matchesList`
- Method: GET
- URL: `{{apiBaseUrl}}/api/matches?detection_id={{route.params.id}}`
- Headers: Authorization, Content-Type

### 1.9 Detection Artifacts
- Name: `artifactsList`
- Method: GET
- URL: `{{apiBaseUrl}}/api/detections/{{route.params.id}}/artifacts`
- Headers: Authorization, Content-Type

### 1.10 Case Events (Audit)
- Name: `caseEventsDetection`
- Method: GET
- URL: `{{apiBaseUrl}}/api/case-events?entity_type=detection_event&entity_id={{route.params.id}}`
- Headers: Authorization, Content-Type

### 1.11 Case Events (Match Audit - Optional)
- Name: `caseEventsMatch`
- Method: GET
- URL: `{{apiBaseUrl}}/api/case-events?entity_type=match&entity_id={{selectedMatchId}}`
- Headers: Authorization, Content-Type

---

## Phase 2 — Pages & Routes

Create these pages:
- `/settings`
- `/detections`
- `/detections/new`
- `/detections/:id`

### Page 1 — Settings (`/settings`)

**UI Elements**
- Input: API Base URL (prefill `apiBaseUrl`, editable)
- Input: API Key (password)
- Button: “Save”
- Button: “Test Connection”

**Bindings**
- Save button:
  - Write API Base URL to secure storage `apiBaseUrl`
  - Write API Key to secure storage `apiKey`
  - Refresh global variables (optional reload)

- Test Connection button:
  - Trigger `TestConnection`
  - On success → Navigate to `/detections`
  - On 401/403 → show “Invalid API key”

### Page 2 — Detections List (`/detections`)

**On Page Load**
- Trigger `DetectionsList`

**UI Elements**
- Filters (client-side):
  - State dropdown
  - Source type dropdown/text filter
  - Search input for source_locator
- Table columns:
  - detected_at
  - source_type
  - source_locator (LinkOut)
  - state (StateBadge)
  - match status (optional; omit if not fetching per-row)
- CTA button: “Create Detection” → `/detections/new`

**Row Action**
- Row click → Navigate to `/detections/{{id}}`

**Errors**
- 401/403 → redirect `/settings`
- 404 → “Not found or not authorized”
- 500/network → show retry banner

### Page 3 — Create Detection (`/detections/new`)

**Form Fields**
- source_type (required)
- source_locator (required)
- detected_at (optional)
- notes (optional)

**Submit Action**
- Trigger `DetectionCreate`
- On success → Navigate to `/detections/{{response.id}}`
- On 400/422 → show inline validation

### Page 4 — Detection Detail (`/detections/:id`)

**On Page Load**
- Trigger `DetectionDetail`

**Header**
- StateBadge
- detected_at
- source_locator (LinkOut)
- detection id (copy)

**State Actions**
Buttons:
- Mark Triaged
- Mark Confirmed
- Mark False Positive
- Ignore

Each action:
1) Open ConfirmModalWithReason (reason required)
2) Call `DetectionStateUpdate` with `{ state, reason }`
3) On success → refresh `DetectionDetail` + toast “State updated and recorded”

**Matches Section**
- Bind Matches tab to `matchesList` collection
- On load: trigger `matchesList`
- Create Match form:
  - detection_event_id (prefill from route)
  - work_id (required UUID)
  - confidence (percent input; convert to 0..1)
  - method
  - rationale (required)
- On submit: trigger `MatchCreate`, then refresh `matchesList` + `caseEventsDetection`
- Match cards:
  - Show confidence, decision_state, rationale
  - Accept/Reject buttons → ConfirmModalWithReason → `MatchDecision` → refresh `matchesList` + `caseEventsDetection` + `caseEventsMatch` (if shown)
  - (Optional) On select match → set `selectedMatchId` and trigger `caseEventsMatch`

**Artifacts Section**
- On load: trigger `artifactsList`
- Empty state: “No artifacts yet.”

**Audit Section**
- On load: trigger `caseEventsDetection`
- Empty state: “No audit events yet.”

**Errors**
- 401/403 → redirect `/settings`
- 404 → “Not found or not authorized”
- 500/network → show retry banner

---

## Phase 3 — Global Error Handling

Create an `ErrorBanner` component and reuse across pages:
- 401/403 → redirect `/settings` + “Not authorized”
- 404 → “Not found or not authorized”
- 422 → inline validation
- other → “Something went wrong. Try again.”

---

## Phase 4 — Empty States

Show clear empty states for lists when no records exist:
- “No matches yet.”
- “No artifacts yet.”
- “No audit events yet.”
