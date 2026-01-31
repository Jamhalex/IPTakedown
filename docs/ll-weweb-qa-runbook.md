# LL WeWeb QA Runbook

This runbook is designed for non-dev verification of the LL WeWeb app using real API endpoints.

## Preflight

- API base URL is known (example: `http://localhost:5000`)
- Valid API key is available
- CORS allows the `Authorization` header

## Step-by-Step Validation

1) Settings -> Test Connection
- Open `/settings`
- Enter API Base URL (if not preset) and API key
- Click **Test Connection** (GET `/api/me`)
- Expect success -> routed to `/detections`

2) Create a detection
- Go to `/detections/new`
- Fill `source_type` and `source_locator`
- Submit -> expect redirect to `/detections/:id`

3) Verify detection list
- Go to `/detections`
- Confirm the new detection appears in the list
- Open the new detection

4) Open detection detail
- Confirm Overview fields render from the API

5) Change detection state with rationale
- Click **Mark Triaged** (or another state)
- Enter rationale and confirm
- Expect state update in header
- Verify audit timeline shows a new event

6) Create match with confidence
- In **Matches**, submit a match with required fields
- Expect a new match row with decision_state `pending`

7) Decide match with rationale
- Click **Accept** (or Reject), enter rationale, confirm
- Expect decision_state updated
- Verify match audit timeline entry (if enabled)
- Verify detection audit timeline updated

8) Verify artifacts render
- If artifacts exist, confirm the list renders URIs

9) Optional: cross-org access fails cleanly
- Change detection ID in the URL to another org's ID
- Expect 403/404 and "Not authorized" or redirect to `/settings`

## Troubleshooting

- 401/403 -> invalid or expired API key; recheck key + org scope
- Empty audit timeline -> entity_id mismatch or limit set too low
- Matches not updating -> missing refresh rule after POST/PATCH
- CORS errors -> backend CORS config missing `Authorization`
