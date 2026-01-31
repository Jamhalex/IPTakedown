# WeWeb Frontend Setup — TECHLAW Module 01 (Detections + Matches)

This document describes how to configure a WeWeb frontend that connects to the TECHLAW backend via REST + API key. It follows the repo rules (US DMCA-centric, human-in-the-loop, no automated enforcement).

## Scope / Non‑Negotiables

- API key is **never** hardcoded. Use WeWeb **Secure Storage** (or Env vars for base URL only).
- Org isolation is enforced by the backend API key; the UI must **never** mix org data.
- Every triage or match decision requires a **human confirmation** and **rationale** field.
- No automated enforcement; UI is for review/decisions only.
- Errors are handled gracefully (auth/network/validation).

## Environment Configuration

WeWeb Environment Variables:
- `API_BASE_URL` (e.g., `http://localhost:5000` or deployed base URL)

WeWeb Secure Storage:
- `apiKey` (user-provided API key; stored securely)

## Global State / Data Model

Global state:
- `apiBaseUrl` ← `API_BASE_URL`
- `apiKey` ← secure storage

Collections (WeWeb data sources):
- `detections` → GET `/api/detections`
- `detectionDetail` → GET `/api/detections/:id`
- `matches` → POST `/api/matches` (creation response)
- `matchDecision` → PATCH `/api/matches/:id/decision` (decision response)
- `caseEvents` → GET `/api/case-events?entity_type=...&entity_id=...`

Note: match lists, detection artifacts, and case events are exposed over HTTP in the current backend.

## REST Request Configuration (WeWeb)

Base URL:
- Set all REST data sources to `{{apiBaseUrl}}`.

Headers:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json` for POST/PATCH

Error handling (global or per-request):
- `401/403` → redirect to Settings/API Key page
- `400/422` → show validation details in page error banner
- network error → show retry CTA

## Reusable Components (WeWeb)

- **API Key Gate**: blocks app until `apiKey` exists; routes to Settings page.
- **Error Banner**: renders latest request error (auth/validation/network).
- **State Badge**: visual state for `new|triaged|confirmed|false_positive|ignored`.
- **Confidence Pill**: converts `0–1` to percent (`0.82` → `82%`).
- **Audit Timeline**: container component that renders `case_event` list when available.

## Pages

### 1) Settings / API Key

Purpose: set `apiBaseUrl` and `apiKey` securely.

Elements:
- Text input: `apiBaseUrl` (persisted in environment or local settings)
- Secure input: `apiKey` (store in WeWeb Secure Storage)
- “Test Connection” button:
  - Call `GET /api/detections?limit=1` (limit param is ignored by backend but harmless)
  - On success → route to Detections List
  - On failure → show error banner

### 2) Detections List

Data source:
- GET `/api/detections`

Columns:
- `detected_at` (local timezone)
- `source_type`
- `source_locator` (link)
- `state` (badge)
- `notes` (optional)

Filters:
- State, Source Type, Date Range (client-side filtering; backend has no filters yet)

Row click → Detection Detail

### 3) Detection Detail

Data sources:
- GET `/api/detections/:id`
- **Match list**: GET `/api/matches?detection_id=...`
- **Artifacts**: GET `/api/detections/:id/artifacts`
- **Audit timeline**: GET `/api/case-events?entity_type=detection_event&entity_id=...`

Displayed fields:
- metadata (source, locator, detected_at, state, notes)
- state badge

Actions (require confirmation + rationale):
- “Mark Triaged” → PATCH `/api/detections/:id/state`
- “Mark Confirmed” → PATCH `/api/detections/:id/state`
- “Mark False Positive” → PATCH `/api/detections/:id/state`
- “Ignore” → PATCH `/api/detections/:id/state`

Modal requirements:
- Confirm action
- Require rationale text

### 4) Create Detection (Manual)

Data source:
- POST `/api/detections`

Fields:
- `source_type` (required)
- `source_locator` (required)
- `detected_at` (optional; ISO-8601)
- `notes` (optional)

On success:
- Route to Detection Detail page for created ID

### 5) Match Review

Use cases:
- Create new match
- Record decision on match (accept/reject/pending)

Data sources:
- POST `/api/matches`
- PATCH `/api/matches/:id/decision`

Create match fields:
- `detection_event_id` (required)
- `work_id` (required UUID)
- `confidence` (0–1)
- `method` (required)
- `rationale` (optional)

Decision fields:
- `decision_state` (accepted/rejected/pending)
- `rationale` (required for review actions)

Notes:
- Match list endpoint is available for detection-scoped display.

### 6) Audit Log View (Optional)

The HTTP API exposes case events.
- Use GET `/api/case-events?entity_type=...&entity_id=...` to render timelines.

## UX & Auditability Signals

- Always show `state`, `decision_state`, `confidence`, and `rationale`.
- For any human action, show a confirmation modal + required rationale.
- Display `actor_id` fields when present to signal attribution.

## Known Backend Gaps (Current Code)

- None for Module 01 (detections + matches + audit timeline endpoints are available).

## Security Notes

- Do not persist API keys in URL params or non-secure storage.
- Never attempt to merge data across org contexts.
- Handle 401/403 by forcing Settings page.
