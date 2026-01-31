# WeWeb QA Walkthrough - TECHLAW Module 01

This is a literal, click-by-click script to validate the MVP flow.

## 1) Set API Key

1. Open the app -> you should land on **/settings**.
2. Enter `API Base URL` (or leave default if env-configured).
3. Enter API key (secure input).
4. Click **Test Connection** (GET `/api/me`).
5. Expect success -> navigate to **/detections**. If error, see banner.

## 2) Load Detections

1. On **/detections**, confirm a list loads.
2. Verify columns display: detected_at, source_type, source_locator, state.
3. Click a row -> you should navigate to **/detections/:id**.

## 3) Create Detection

1. Go to **/detections/new**.
2. Fill `source_type` and `source_locator`.
3. Click **Create**.
4. Expect redirect to **/detections/:id** with the new record.

## 4) Triage Detection (with reason)

1. On Detection Detail, click **Mark Triaged**.
2. Confirm modal appears.
3. Enter rationale.
4. Confirm -> state updates to `triaged`.
5. Verify audit timeline shows a new event.

## 5) Create Match (confidence bounds)

1. On Detection Detail, open **Matches**.
2. Enter `detection_event_id`, `work_id`, `confidence`, `method`.
3. Submit **Create Match**.
4. Confirm a new match row appears with decision_state `pending`.
5. Try `confidence = 1.1` -> expect error banner (422).

## 6) Accept/Reject Match

1. In the match row, click **Accept**.
2. Enter rationale and confirm.
3. Expect decision_state updated to `accepted`.
4. Verify match audit timeline entry (if per-match audit is enabled).
5. Verify detection audit timeline includes a match decision event.

## 7) Artifacts + Audit Timeline

1. In **Artifacts**, confirm list renders URIs when artifacts exist.
2. In **Audit**, confirm events are ordered by created_at ASC.

## 8) Cross-Org Access Guard

1. Manually change detection ID in URL to a different org's ID.
2. Expect `403` or `404`.
3. UI should show "Not authorized" and/or redirect to **/settings**.
