#!/usr/bin/env bash
set -euo pipefail

# Module 02 QA commands (Authorization-only)
# Requires:
#   API_BASE_URL (e.g. http://localhost:5000)
#   API_KEY (raw API key)
# Optional:
#   API_KEY_BAD (if set, runs a 401 check)

if [[ -z "${API_BASE_URL:-}" ]]; then
  echo "Missing API_BASE_URL" >&2
  exit 1
fi

if [[ -z "${API_KEY:-}" ]]; then
  echo "Missing API_KEY" >&2
  exit 1
fi

request_json() {
  local url="$1"
  local output="$2"
  local status

  status=$(curl -sS -o "$output" -w "%{http_code}" \
    -H "Authorization: Bearer ${API_KEY}" \
    -H "Content-Type: application/json" \
    "$url")

  if [[ "$status" -ge 400 ]]; then
    echo "Request failed: $url (HTTP $status)" >&2
    exit 1
  fi
}

extract_first_id() {
  local input="$1"
  python - "$input" <<'PY'
import json
import sys
path = sys.argv[1]
with open(path, 'r', encoding='utf-8') as f:
    payload = json.load(f)
rows = payload.get('data') or []
if not rows:
    print("", end="")
    sys.exit(0)
print(rows[0].get('id', ''), end="")
PY
}

# 1) Clients
request_json "${API_BASE_URL}/api/clients" "/tmp/module02_clients.json"

CLIENT_ID=$(extract_first_id "/tmp/module02_clients.json")
if [[ -z "$CLIENT_ID" ]]; then
  echo "No clients found in /tmp/module02_clients.json" >&2
  exit 1
fi

# 2) Matters for client
request_json "${API_BASE_URL}/api/matters?client_id=${CLIENT_ID}" "/tmp/module02_matters.json"

MATTER_ID=$(extract_first_id "/tmp/module02_matters.json")
if [[ -z "$MATTER_ID" ]]; then
  echo "No matters found in /tmp/module02_matters.json" >&2
  exit 1
fi

# 3) Notices for matter
request_json "${API_BASE_URL}/api/notices?matter_id=${MATTER_ID}" "/tmp/module02_notices.json"

# 4) Missing param checks (expect 400)
status_missing_client=$(curl -sS -o "/tmp/module02_matters_missing_param.json" -w "%{http_code}" \
  -H "Authorization: Bearer ${API_KEY}" \
  -H "Content-Type: application/json" \
  "${API_BASE_URL}/api/matters")
if [[ "$status_missing_client" != "400" ]]; then
  echo "Expected 400 for missing client_id, got $status_missing_client" >&2
  exit 1
fi

status_missing_matter=$(curl -sS -o "/tmp/module02_notices_missing_param.json" -w "%{http_code}" \
  -H "Authorization: Bearer ${API_KEY}" \
  -H "Content-Type: application/json" \
  "${API_BASE_URL}/api/notices")
if [[ "$status_missing_matter" != "400" ]]; then
  echo "Expected 400 for missing matter_id, got $status_missing_matter" >&2
  exit 1
fi

# 5) Optional auth check (expect 401)
if [[ -n "${API_KEY_BAD:-}" ]]; then
  status_bad_key=$(curl -sS -o "/tmp/module02_clients_bad_key.json" -w "%{http_code}" \
    -H "Authorization: Bearer ${API_KEY_BAD}" \
    -H "Content-Type: application/json" \
    "${API_BASE_URL}/api/clients")
  if [[ "$status_bad_key" != "401" ]]; then
    echo "Expected 401 for bad API key, got $status_bad_key" >&2
    exit 1
  fi
fi

echo "Module 02 QA commands completed successfully."
