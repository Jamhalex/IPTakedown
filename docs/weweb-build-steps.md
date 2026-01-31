# WeWeb Build Steps - TECHLAW Module 01 (Detections + Matches)

This is a click-path style build package for WeWeb that matches the **actual** backend API. It includes a safe API key gate, org-scoped workflows, and human review actions only.

## Project Variables

Environment variables:
- `API_BASE_URL` (example: `http://localhost:5000`)

Secure Storage keys:
- `apiKey` (secure)
- `apiBaseUrl` (optional override if you want to allow per-user base URL)

## Global Workflow

On app load:
- If `apiKey` is missing -> route to `/settings`.
- If present -> load Detections List.

## WeWeb Click-Path Build Steps

### 1) Create Pages + Routes

Create the following pages:
- `/settings` -> **Settings / API Key**
- `/detections` -> **Detections List**
- `/detections/:id` -> **Detection Detail**
- `/detections/new` -> **Create Detection**

### 2) Configure Environment Variable

- Go to **Project Settings -> Environment Variables**
- Add `API_BASE_URL` with your backend base URL

### 3) Add Secure Storage Keys

- Go to **App Settings -> Secure Storage**
- Add key `apiKey` (string)
- Add key `apiBaseUrl` (string, optional)

### 4) Create Global State

- Create global variables:
  - `apiBaseUrl` = `secure.apiBaseUrl || Env.API_BASE_URL`
  - `apiKey` = Secure Storage `apiKey`

### 5) Create REST Data Sources

In **Data -> Collections (REST)** create these collections:

**Test Connection**
- Method: GET
- URL: `{{apiBaseUrl}}/api/me`
- Headers:
  - `Authorization: Bearer {{apiKey}}`
  - `Content-Type: application/json`

**Detections (list)**
- Method: GET
- URL: `{{apiBaseUrl}}/api/detections`
- Headers:
  - `Authorization: Bearer {{apiKey}}`
  - `Content-Type: application/json`

**Detection Detail**
- Method: GET
- URL: `{{apiBaseUrl}}/api/detections/{{route.params.id}}`
- Headers: same as above

**Create Detection**
- Method: POST
- URL: `{{apiBaseUrl}}/api/detections`
- Headers: same as above
- Body (bind to form):
  - `source_type`, `source_locator`, `detected_at`, `notes`

**Update Detection State**
- Method: PATCH
- URL: `{{apiBaseUrl}}/api/detections/{{route.params.id}}/state`
- Headers: same as above
- Body: `{ state, reason }`

**Create Match**
- Method: POST
- URL: `{{apiBaseUrl}}/api/matches`
- Headers: same as above
- Body: `{ detection_event_id, work_id, confidence, method, rationale }`

**Match Decision**
- Method: PATCH
- URL: `{{apiBaseUrl}}/api/matches/{{matchId}}/decision`
- Headers: same as above
- Body: `{ decision_state, rationale }`

**Matches (list)**
- Method: GET
- URL: `{{apiBaseUrl}}/api/matches?detection_id={{route.params.id}}`
- Headers: same as above

**Detection Artifacts**
- Method: GET
- URL: `{{apiBaseUrl}}/api/detections/{{route.params.id}}/artifacts`
- Headers: same as above

**Case Events (Detection)**
- Method: GET
- URL: `{{apiBaseUrl}}/api/case-events?entity_type=detection_event&entity_id={{route.params.id}}&limit=200`
- Headers: same as above

**Case Events (Match, optional)**
- Method: GET
- URL: `{{apiBaseUrl}}/api/case-events?entity_type=match&entity_id={{selectedMatchId}}&limit=200`
- Headers: same as above

### 6) Build Pages

**Settings / API Key**
- Inputs:
  - API Base URL (optional) -> stores `apiBaseUrl` in secure storage
  - API Key -> stores `apiKey` in secure storage
- "Test Connection" button:
  - Trigger `Test Connection` request
  - On success -> route to `/detections`
  - On error -> show Error Banner

**Detections List**
- Data table bound to `Detections (list)`
- Columns: `detected_at`, `source_type`, `source_locator`, `state`, `notes`
- Filters (client-side): state, source_type, date range
- Row click -> route to `/detections/{{id}}`

**Detection Detail**
- Bind to `Detection Detail` request
- Show: source_type, source_locator, detected_at, state, notes
- Actions (each with confirmation modal + rationale input):
  - Mark Triaged / Confirmed / False Positive / Ignore
  - Each action calls `Update Detection State`
- Matches list:
  - Bind to `Matches (list)`
  - Create match (POST), then refresh match list + detection case-events
  - Decision action (PATCH), then refresh match list + detection case-events (+ match case-events if shown)
- Artifacts list:
  - Bind to `Detection Artifacts`
- Audit timeline:
  - Bind to `Case Events (Detection)` (created_at ASC; default limit=200, max=500)
  - Optional per-match timeline bound to `Case Events (Match)` when a row is selected

**Create Detection**
- Form inputs: `source_type`, `source_locator`, `detected_at`, `notes`
- Submit -> `Create Detection`
- On success -> route to `/detections/{{response.id}}`

### 7) Add Error Banner Behavior

Create a reusable error banner component and:
- Show for 400/422 (validation)
- Show for network errors
- For 401/403 -> redirect to `/settings` and show "Not authorized" message

## Required Non-Negotiables (Implemented)

- API key never hardcoded; secure storage only
- `Authorization` header is required by backend
- Human confirmation + rationale required for state/decision changes
- Cross-org access displays "Not authorized" on 403/404
