# WeWeb MVP Acceptance Checklist — TECHLAW Module 01

Use this checklist to validate the MVP flow for detections + matches.

## Preconditions

- Backend API is running and reachable.
- `API_BASE_URL` is set in WeWeb.
- A valid API key exists for the org you are testing.

## Checklist

1) **API Key Gate**
- Enter API base URL + API key.
- Click “Test Connection” (GET `/api/detections?limit=1`).
- Success routes to Detections List; failure shows error banner.

2) **Create Detection (Manual)**
- Create a detection with source_type + source_locator.
- Verify response returns a detection_event with state `new`.
- Page routes to Detection Detail with the new ID.

3) **Triage Detection**
- From Detection Detail, click “Mark Triaged”.
- Confirm modal appears; rationale required.
- PATCH `/api/detections/:id/state` returns updated state `triaged`.

4) **Create Match**
- Open Match Review page.
- Create match with detection_event_id, work_id, confidence, method.
- Verify match response includes decision_state `pending`.

5) **Accept/Reject Match**
- Submit decision with rationale.
- PATCH `/api/matches/:id/decision` returns updated decision_state.

6) **Audit Timeline (Backend-dependent)**
- If `/api/case-events` exists, verify timeline updates after each action.
- If not available, verify UI shows “Audit log unavailable (backend endpoint not available)”.

7) **Cross-Org Access Guard**
- Attempt to access another org’s detection ID or match ID.
- Confirm response is `403` or `404` and UI shows “Not authorized”.

## Expected Error Handling

- 401/403 → redirect to Settings/API Key
- 400/422 → validation errors rendered inline
- network failure → error banner with retry
