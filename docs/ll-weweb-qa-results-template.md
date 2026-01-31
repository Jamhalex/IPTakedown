# LL WeWeb QA Results - Module 01 (Template)

Use this template to record PASS/FAIL for each step. Replace placeholders with actual values.

## Run Metadata

- Date:
- WeWeb project name:
- Backend base URL:
- Executed by:
- Detection ID:
- Match ID:

## Step Results (PASS/FAIL + notes)

1) Settings -> Test Connection (GET `/api/me`): [PASS/FAIL] - Notes:
2) Create detection (POST `/api/detections`): [PASS/FAIL] - Notes:
3) Verify detection list (GET `/api/detections`): [PASS/FAIL] - Notes:
4) Open detection detail (GET `/api/detections/:id`): [PASS/FAIL] - Notes:
5) Change detection state with rationale (PATCH `/api/detections/:id/state`): [PASS/FAIL] - Notes:
6) Verify audit timeline entry (GET `/api/case-events` for detection_event): [PASS/FAIL] - Notes:
7) Create match with confidence (POST `/api/matches`): [PASS/FAIL] - Notes:
8) Verify match appears in list (GET `/api/matches?detection_id=...`): [PASS/FAIL] - Notes:
9) Decide match with rationale (PATCH `/api/matches/:id/decision`): [PASS/FAIL] - Notes:
10) Verify match audit timeline (GET `/api/case-events` for match): [PASS/FAIL] - Notes:
11) Verify artifacts list renders (GET `/api/detections/:id/artifacts`): [PASS/FAIL] - Notes:
12) Refresh persistence check (repeat GETs after state/decision changes): [PASS/FAIL] - Notes:
13) Optional - cross-org denial (403/404 expected): [PASS/FAIL/NA] - Notes:

## Issues / Notes

- 

## Sign-off

Sign-off: [PENDING]
