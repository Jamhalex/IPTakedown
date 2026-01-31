#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  . "$ROOT_DIR/.env"
  set +a
fi

if [[ -f "$ROOT_DIR/data/rights/.env" ]]; then
  set -a
  . "$ROOT_DIR/data/rights/.env"
  set +a
fi

export UI_BASE_DIR="${UI_BASE_DIR:-$ROOT_DIR}"
export SEARCH_PROVIDER="${SEARCH_PROVIDER:-none}"
export SEARCH_MAX_QUERIES="${SEARCH_MAX_QUERIES:-12}"
export SEARCH_MAX_RESULTS_PER_QUERY="${SEARCH_MAX_RESULTS_PER_QUERY:-10}"
export SEARCH_RATE_LIMIT_RPM="${SEARCH_RATE_LIMIT_RPM:-30}"
export SEARCH_REGION="${SEARCH_REGION:-us}"
export SEARCH_SAFE="${SEARCH_SAFE:-active}"

has_key="no"
if [[ -n "${SERPAPI_API_KEY:-}" ]]; then
  has_key="yes"
fi

echo "Config: provider=$SEARCH_PROVIDER has_key=$has_key region=$SEARCH_REGION safe=$SEARCH_SAFE max_queries=$SEARCH_MAX_QUERIES rpm=$SEARCH_RATE_LIMIT_RPM"

# shellcheck disable=SC1091
source "$ROOT_DIR/.venv/bin/activate"

python -c 'from ui.app import UIApp; UIApp().run(host="127.0.0.1", port=5000)'
