"""
API key authentication for Flask boundary.

- Expects: Authorization: Bearer <RAW_KEY>
- Stores only sha256 hash in DB (api_keys.key_hash)
- api_keys.actor_id is required to resolve actor attribution
- Enforces: is_active = true AND revoked_at IS NULL
- Attaches auth context to flask.g for downstream use.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any, Dict, Set

try:
    from flask import abort, g, request as flask_request
except ImportError:  # pragma: no cover - Flask optional in headless setups
    abort = None  # type: ignore[assignment]
    g = None  # type: ignore[assignment]
    flask_request = None  # type: ignore[assignment]

from ..db import fetch_one


# ---- Configuration ----

ALLOWED_PATHS: Set[str] = {
    "/health",
    "/status",
}

# Use env var to allow running locally without auth while developing
# (default: auth ON)
AUTH_ENABLED = os.getenv("IPTAKEDOWN_AUTH_ENABLED", "1") == "1"

# ---- Helpers ----

def sha256_hex(value: str) -> str:
    """Return lowercase hex sha256 digest for a string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ---- Public API ----

def require_api_key_flask(req=flask_request) -> Dict[str, Any]:
    """
    Validate API key for a Flask request.

    On success:
      - returns the api_key row (dict)
      - sets flask.g.api_key_context

    On failure:
      - aborts with 401
    """
    if not AUTH_ENABLED:
        g.api_key_context = {
            "id": None,
            "org_id": None,
            "scope": "dev-bypass",
            "name": "dev-bypass",
        }
        return g.api_key_context

    if abort is None or flask_request is None or g is None:
        raise RuntimeError("Flask is required for API key enforcement.")
    if req.path in ALLOWED_PATHS:
        return {
            "id": None,
            "org_id": None,
            "scope": "public",
            "name": "public",
        }

    auth = req.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        abort(401, description="Missing API key")

    raw_key = auth.split(" ", 1)[1].strip()
    if not raw_key:
        abort(401, description="Missing API key")

    key_hash = sha256_hex(raw_key)

    row = fetch_one(
        """
        SELECT api_keys.id, api_keys.org_id, api_keys.actor_id,
               api_keys.name, api_keys.scope, api_keys.is_active
        FROM api_keys
        JOIN actors
          ON actors.id = api_keys.actor_id
         AND actors.org_id = api_keys.org_id
        WHERE api_keys.key_hash = %s
          AND api_keys.is_active = true
          AND api_keys.revoked_at IS NULL
        LIMIT 1
        """,
        (key_hash,),
    )

    if not row:
        abort(401, description="Invalid API key")

    # Attach to request context for downstream authorization + audit logging
    g.api_key_context = {
        "id": row["id"],
        "org_id": row["org_id"],
        "actor_id": row["actor_id"],
        "scope": row["scope"],
        "name": row["name"],
    }
    return g.api_key_context


def require_scope_flask(*allowed_scopes: str) -> None:
    """
    Enforce that the current request's API key scope is in allowed_scopes.
    Call this inside handlers when needed, OR create per-route decorators later.
    """
    ctx = getattr(g, "api_key_context", None)
    if not ctx:
        abort(401, description="Missing API key context")

    if g is None or abort is None:
        raise RuntimeError("Flask is required for scope enforcement.")
    if ctx["scope"] not in set(allowed_scopes):
        abort(403, description="Insufficient API key scope")
