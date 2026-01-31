#!/usr/bin/env bash
# Run:
#   export API_BASE_URL="https://your-backend.example.com"
#   export API_KEY="your-raw-api-key"
#   bash docs/ll-weweb-qa-commands.sh
#
# Outputs are written to /tmp/qa_*.json.

set -euo pipefail

if [ -z "${API_BASE_URL:-}" ]; then
  echo "API_BASE_URL is required." >&2
  exit 1
fi

if [ -z "${API_KEY:-}" ]; then
  echo "API_KEY is required." >&2
  exit 1
fi

API_BASE_URL="${API_BASE_URL%/}"

curl_json() {
  local method="$1"
  local url="$2"
  local outfile="$3"
  local payload="${4:-}"
  local status

  if [ -n "$payload" ]; then
    status=$(curl -sS -o "$outfile" -w "%{http_code}" \
      -X "$method" \
      -H "Authorization: Bearer $API_KEY" \
      -H "Content-Type: application/json" \
      "$url" \
      --data "$payload")
  else
    status=$(curl -sS -o "$outfile" -w "%{http_code}" \
      -X "$method" \
      -H "Authorization: Bearer $API_KEY" \
      "$url")
  fi

  if [ "$status" -ge 400 ]; then
    echo "HTTP $status for $method $url" >&2
    echo "Response saved to $outfile" >&2
    exit 1
  fi
}

echo "1) GET /api/me"
curl_json "GET" "$API_BASE_URL/api/me" "/tmp/qa_me.json"

DETECTED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
DETECTION_PAYLOAD=$(cat <<JSON
{"source_type":"manual","source_locator":"qa://weweb","matter_id":null,"notes":"LL WeWeb QA detection","detected_at":"$DETECTED_AT"}
JSON
)

echo "2) POST /api/detections"
curl_json "POST" "$API_BASE_URL/api/detections" "/tmp/qa_detection_create.json" "$DETECTION_PAYLOAD"

DETECTION_ID=$(python3 - <<'PY'
import json
with open("/tmp/qa_detection_create.json", "r", encoding="utf-8") as handle:
    data = json.load(handle)
value = data.get("id", "")
print(value)
PY
)

if [ -z "$DETECTION_ID" ]; then
  echo "Failed to read detection id from /tmp/qa_detection_create.json" >&2
  exit 1
fi

echo "DETECTION_ID=$DETECTION_ID"

echo "3) GET /api/detections"
curl_json "GET" "$API_BASE_URL/api/detections" "/tmp/qa_detections_list.json"

echo "4) GET /api/detections/:id"
curl_json "GET" "$API_BASE_URL/api/detections/$DETECTION_ID" "/tmp/qa_detection_get.json"

STATE_PAYLOAD=$(cat <<JSON
{"state":"triaged","reason":"QA verification"}
JSON
)

echo "5) PATCH /api/detections/:id/state"
curl_json "PATCH" "$API_BASE_URL/api/detections/$DETECTION_ID/state" "/tmp/qa_detection_state.json" "$STATE_PAYLOAD"

echo "6) GET /api/case-events (detection_event)"
curl_json "GET" "$API_BASE_URL/api/case-events?entity_type=detection_event&entity_id=$DETECTION_ID&limit=200" "/tmp/qa_case_events_detection.json"

WORK_ID=$(python3 - <<'PY'
import uuid
print(uuid.uuid4())
PY
)

MATCH_PAYLOAD=$(cat <<JSON
{"detection_event_id":"$DETECTION_ID","work_id":"$WORK_ID","pair_id":null,"confidence":0.92,"method":"manual","rationale":"LL WeWeb QA match"}
JSON
)

echo "7) POST /api/matches"
curl_json "POST" "$API_BASE_URL/api/matches" "/tmp/qa_match_create.json" "$MATCH_PAYLOAD"

MATCH_ID=$(python3 - <<'PY'
import json
with open("/tmp/qa_match_create.json", "r", encoding="utf-8") as handle:
    data = json.load(handle)
value = data.get("id", "")
print(value)
PY
)

if [ -z "$MATCH_ID" ]; then
  echo "Failed to read match id from /tmp/qa_match_create.json" >&2
  exit 1
fi

echo "MATCH_ID=$MATCH_ID"

echo "8) GET /api/matches?detection_id=..."
curl_json "GET" "$API_BASE_URL/api/matches?detection_id=$DETECTION_ID&limit=200" "/tmp/qa_matches_list.json"

DECISION_PAYLOAD=$(cat <<JSON
{"decision_state":"accepted","rationale":"LL WeWeb QA decision"}
JSON
)

echo "9) PATCH /api/matches/:id/decision"
curl_json "PATCH" "$API_BASE_URL/api/matches/$MATCH_ID/decision" "/tmp/qa_match_decision.json" "$DECISION_PAYLOAD"

echo "10) GET /api/case-events (match)"
curl_json "GET" "$API_BASE_URL/api/case-events?entity_type=match&entity_id=$MATCH_ID&limit=200" "/tmp/qa_case_events_match.json"

echo "11) GET /api/detections/:id/artifacts"
curl_json "GET" "$API_BASE_URL/api/detections/$DETECTION_ID/artifacts?limit=200" "/tmp/qa_detection_artifacts.json"

echo "Done. Outputs written to /tmp/qa_*.json"
