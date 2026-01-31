from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple
from uuid import UUID

try:
    from flask import Blueprint, Flask, g, request
except ImportError:  # pragma: no cover - optional dependency for HTTP UI/tests
    Blueprint = None
    Flask = None
    g = None
    request = None

import os
import uuid

from engine import case_export, techlaw

from .auth.api_keys import require_api_key_flask
from .db import fetch_all, fetch_one

try:
    from psycopg2.errors import CheckViolation
except ImportError:  # pragma: no cover - optional dependency for HTTP/UI tests
    CheckViolation = None  # type: ignore[assignment]

API_PAGE_LIMIT = 200
CASE_EVENTS_MAX_LIMIT = 500
CORS_ALLOW_ORIGINS = os.getenv("CORS_ALLOW_ORIGINS", "*")
ALLOWED_DETECTION_STATES = {"new", "triaged", "confirmed", "false_positive", "ignored"}
ALLOWED_CASE_EVENT_TYPES = {"detection_event", "match"}

CLIENTS_SQL = """
SELECT id, org_id, name, created_at
FROM clients
WHERE org_id = %s
ORDER BY created_at DESC
LIMIT 200
"""

MATTERS_SQL = """
    SELECT id, client_id, title, status, created_at
    FROM matters
    WHERE org_id = %s
      AND client_id = %s
    ORDER BY created_at DESC
    LIMIT 200
    """

NOTICES_SQL = """
SELECT id, matter_id, provider_id, status, created_at
FROM notices
WHERE org_id = %s
  AND matter_id = %s
ORDER BY created_at DESC
LIMIT 200
"""

DETECTIONS_SQL = """
SELECT id, org_id, matter_id, source_type, source_locator, detected_at, state,
       created_at, created_by_actor_id, notes
FROM detection_event
WHERE org_id = %s
ORDER BY created_at DESC
LIMIT 200
"""

DETECTION_BY_ID_SQL = """
SELECT id
FROM detection_event
WHERE id = %s
  AND org_id = %s
LIMIT 1
"""

MATCH_BY_ID_SQL = """
SELECT *
FROM match
WHERE id = %s
  AND org_id = %s
LIMIT 1
"""

MATCH_BY_DETECTION_SQL = """
SELECT *
FROM match
WHERE org_id = %s
  AND detection_event_id = %s
ORDER BY created_at ASC
LIMIT %s
"""

ARTIFACTS_BY_DETECTION_SQL = """
SELECT *
FROM detection_artifact
WHERE org_id = %s
  AND detection_event_id = %s
ORDER BY created_at ASC
LIMIT %s
"""

CASE_EVENTS_SQL = """
SELECT *
FROM case_event
WHERE org_id = %s
  AND entity_type = %s
  AND entity_id = %s
ORDER BY created_at ASC
LIMIT %s
"""


def _is_valid_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except ValueError:
        return False


def _fetch_rows(sql: str, params: Optional[Iterable[Any]] = None) -> List[Dict[str, Any]]:
    return fetch_all(sql, params or ())


def _cors_allow_origin() -> str:
    allowed = [origin.strip() for origin in CORS_ALLOW_ORIGINS.split(",") if origin.strip()]
    if not allowed:
        return "*"
    if "*" in allowed:
        return "*"
    origin = request.headers.get("Origin") if request else None
    if origin and origin in allowed:
        return origin
    return allowed[0]


def _api_error(message: str, status: int = 400) -> Tuple[Dict[str, str], int]:
    return {"error": message}, status


def _parse_limit(
    raw: Optional[str],
    *,
    default_limit: int = API_PAGE_LIMIT,
    max_limit: int = API_PAGE_LIMIT,
) -> Tuple[Optional[int], Optional[Tuple[Dict[str, str], int]]]:
    if raw is None or str(raw).strip() == "":
        return default_limit, None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None, _api_error("limit must be an integer", 400)
    if value <= 0:
        return None, _api_error("limit must be positive", 400)
    return min(value, max_limit), None


def _api_context() -> techlaw.RequestContext:
    if g is None:
        raise RuntimeError("Flask is required for API context.")
    ctx = getattr(g, "api_key_context", None)
    if not ctx or not ctx.get("org_id") or not ctx.get("actor_id"):
        raise RuntimeError("Missing API key context")
    if not techlaw.is_enabled():
        raise RuntimeError("TechLaw is unavailable")
    try:
        org_id = uuid.UUID(str(ctx["org_id"]))
        actor_id = uuid.UUID(str(ctx["actor_id"]))
    except ValueError as exc:
        raise RuntimeError("API key context IDs must be UUIDs") from exc
    return techlaw.RequestContext(
        org_id=org_id,
        actor_id=actor_id,
        actor_type="human",
        actor_display_name=str(ctx.get("name") or ctx.get("actor_id")),
    )


def _api_org_id() -> str:
    if g is None:
        raise RuntimeError("Flask is required for API context.")
    ctx = getattr(g, "api_key_context", None)
    if not ctx or not ctx.get("org_id"):
        raise RuntimeError("Missing API key context")
    return str(ctx["org_id"])


def _handle_techlaw_error(exc: Exception) -> Tuple[Dict[str, str], int]:
    message = str(exc)
    lowered = message.lower()
    if "not found" in lowered:
        return _api_error(message, 404)
    return _api_error(message, 400)


if Flask is None or Blueprint is None:
    def register_http_routes(app: Any) -> None:
        raise RuntimeError("Flask is required to register HTTP routes.")

    def create_http_app() -> Any:
        raise RuntimeError("Flask is required to build the HTTP API.")

else:
    api_bp = Blueprint("api", __name__, url_prefix="/api")

    @api_bp.before_request
    def _auth() -> Optional[Dict[str, Any]]:
        if request.method == "OPTIONS":
            return None
        require_api_key_flask(request)

    @api_bp.after_request
    def _api_cors_headers(response: Any):
        allow_origin = _cors_allow_origin()
        response.headers["Access-Control-Allow-Origin"] = allow_origin
        response.headers["Access-Control-Allow-Headers"] = (
            "Authorization, Content-Type, X-API-Key"
        )
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, OPTIONS"
        if allow_origin != "*":
            response.headers.setdefault("Vary", "Origin")
        return response

    @api_bp.route("", methods=["OPTIONS"])
    @api_bp.route("/<path:subpath>", methods=["OPTIONS"])
    def _api_options(subpath: str = "") -> str:
        return "", 204

    @api_bp.route("/clients", methods=["GET"])
    def _api_clients() -> Dict[str, Any]:
        org_id = _api_org_id()
        rows = _fetch_rows(CLIENTS_SQL, (org_id,))
        return {"data": rows, "meta": {"limit": API_PAGE_LIMIT}}

    @api_bp.route("/matters", methods=["GET"])
    def _api_matters() -> Dict[str, Any]:
        client_id = (request.args.get("client_id") or "").strip()
        if not client_id:
            return {"error": "client_id is required", "field": "client_id"}, 400
        if not _is_valid_uuid(client_id):
            return {"error": "client_id is invalid", "field": "client_id"}, 400
        org_id = _api_org_id()
        rows = _fetch_rows(MATTERS_SQL, (org_id, client_id))
        return {"data": rows, "meta": {"limit": API_PAGE_LIMIT}}

    @api_bp.route("/notices", methods=["GET"])
    def _api_notices() -> Dict[str, Any]:
        matter_id = (request.args.get("matter_id") or "").strip()
        if not matter_id:
            return {"error": "matter_id is required", "field": "matter_id"}, 400
        if not _is_valid_uuid(matter_id):
            return {"error": "matter_id is invalid", "field": "matter_id"}, 400
        org_id = _api_org_id()
        rows = _fetch_rows(NOTICES_SQL, (org_id, matter_id))
        return {"data": rows, "meta": {"limit": API_PAGE_LIMIT}}

    @api_bp.route("/detections", methods=["GET"])
    def _api_detections() -> Dict[str, Any]:
        org_id = _api_org_id()
        rows = _fetch_rows(DETECTIONS_SQL, (org_id,))
        return {"data": rows, "meta": {"limit": API_PAGE_LIMIT}}

    @api_bp.route("/me", methods=["GET"])
    def _api_me() -> Dict[str, Any]:
        ctx = _api_context()
        roles = _fetch_rows(
            """
            SELECT role, scope_type, scope_id
            FROM role_assignments
            WHERE org_id = %s
              AND actor_id = %s
            ORDER BY created_at ASC
            """,
            (str(ctx.org_id), str(ctx.actor_id)),
        )
        return {
            "org_id": str(ctx.org_id),
            "actor_id": str(ctx.actor_id),
            "roles": roles,
        }

    @api_bp.route("/detections/<detection_id>", methods=["GET"])
    def _api_detection_get(detection_id: str):
        try:
            ctx = _api_context()
        except RuntimeError as exc:
            return _api_error(str(exc), 500)
        try:
            detection = techlaw.get_detection_event(ctx, detection_id)
        except techlaw.TechLawError as exc:
            return _handle_techlaw_error(exc)
        if not detection:
            return _api_error("detection_event not found", 404)
        return detection

    @api_bp.route("/detections/<detection_id>/artifacts", methods=["GET"])
    def _api_detection_artifacts(detection_id: str):
        if not _is_valid_uuid(detection_id):
            return _api_error("detection_id is invalid", 400)
        limit, error = _parse_limit(request.args.get("limit"))
        if error:
            return error
        org_id = _api_org_id()
        detection_row = fetch_one(DETECTION_BY_ID_SQL, (detection_id, org_id))
        if not detection_row:
            return _api_error("detection_event not found", 404)
        rows = _fetch_rows(ARTIFACTS_BY_DETECTION_SQL, (org_id, detection_id, limit))
        return {"data": rows, "meta": {"limit": limit}}

    @api_bp.route("/detections", methods=["POST"])
    def _api_detection_create():
        payload = request.get_json(silent=True) or {}
        source_type = (payload.get("source_type") or "").strip()
        source_locator = (payload.get("source_locator") or "").strip()
        if not source_type or not source_locator:
            return _api_error("source_type and source_locator are required", 400)
        try:
            ctx = _api_context()
        except RuntimeError as exc:
            return _api_error(str(exc), 500)
        try:
            detection = techlaw.create_detection_event(
                ctx,
                source_type=source_type,
                source_locator=source_locator,
                matter_id=payload.get("matter_id"),
                notes=payload.get("notes"),
                detected_at=payload.get("detected_at"),
            )
        except techlaw.TechLawError as exc:
            return _handle_techlaw_error(exc)
        if not detection:
            return _api_error("detection_event not created", 500)
        return detection, 201

    @api_bp.route("/detections/<detection_id>/state", methods=["PATCH"])
    def _api_detection_state(detection_id: str):
        payload = request.get_json(silent=True) or {}
        new_state = (payload.get("state") or "").strip()
        if not new_state:
            return _api_error("state is required", 400)
        if new_state not in ALLOWED_DETECTION_STATES:
            return _api_error("state is invalid", 400)
        try:
            ctx = _api_context()
        except RuntimeError as exc:
            return _api_error(str(exc), 500)
        try:
            detection = techlaw.change_detection_state(
                ctx, detection_id, new_state, reason=payload.get("reason")
            )
        except techlaw.TechLawError as exc:
            return _handle_techlaw_error(exc)
        if not detection:
            return _api_error("detection_event not found", 404)
        return detection

    @api_bp.route("/matches", methods=["POST"])
    def _api_match_create():
        payload = request.get_json(silent=True) or {}
        detection_event_id = (payload.get("detection_event_id") or "").strip()
        work_id = (payload.get("work_id") or "").strip()
        method = (payload.get("method") or "").strip()
        if not detection_event_id or not work_id or not method:
            return _api_error("detection_event_id, work_id, and method are required", 400)
        try:
            confidence = float(payload.get("confidence"))
        except (TypeError, ValueError):
            return _api_error("confidence must be a number", 400)
        if confidence < 0 or confidence > 1:
            return _api_error("confidence must be between 0 and 1", 422)
        pair_id = (payload.get("pair_id") or "").strip() or f"pair-{uuid.uuid4()}"
        try:
            ctx = _api_context()
        except RuntimeError as exc:
            return _api_error(str(exc), 500)
        try:
            match_row = techlaw.create_match(
                ctx,
                detection_event_id=detection_event_id,
                work_id=work_id,
                pair_id=pair_id,
                confidence=confidence,
                method=method,
                rationale=payload.get("rationale"),
            )
        except techlaw.TechLawError as exc:
            return _handle_techlaw_error(exc)
        except Exception as exc:  # check constraint or db error
            if CheckViolation is not None and isinstance(exc, CheckViolation):
                return _api_error("confidence must be between 0 and 1", 422)
            raise
        if not match_row:
            return _api_error("match not created", 500)
        return match_row, 201

    @api_bp.route("/matches", methods=["GET"])
    def _api_match_list():
        detection_id = (request.args.get("detection_id") or "").strip()
        if not detection_id:
            return _api_error("detection_id is required", 400)
        if not _is_valid_uuid(detection_id):
            return _api_error("detection_id is invalid", 400)
        limit, error = _parse_limit(request.args.get("limit"))
        if error:
            return error
        org_id = _api_org_id()
        detection_row = fetch_one(DETECTION_BY_ID_SQL, (detection_id, org_id))
        if not detection_row:
            return _api_error("detection_event not found", 404)
        rows = _fetch_rows(MATCH_BY_DETECTION_SQL, (org_id, detection_id, limit))
        return {"data": rows, "meta": {"limit": limit}}

    @api_bp.route("/matches/<match_id>/decision", methods=["PATCH"])
    def _api_match_decision(match_id: str):
        payload = request.get_json(silent=True) or {}
        decision_state = (payload.get("decision_state") or "").strip()
        if not decision_state:
            return _api_error("decision_state is required", 400)
        try:
            ctx = _api_context()
        except RuntimeError as exc:
            return _api_error(str(exc), 500)
        match_row = fetch_one(MATCH_BY_ID_SQL, (match_id, str(ctx.org_id)))
        if not match_row:
            return _api_error("match not found", 404)
        pair_id = match_row.get("pair_id")
        if not pair_id:
            return _api_error("match pair_id not found", 400)
        try:
            updated = techlaw.record_match_decision(
                ctx,
                pair_id=pair_id,
                decision_state=decision_state,
                rationale=payload.get("rationale"),
            )
        except techlaw.TechLawError as exc:
            return _handle_techlaw_error(exc)
        return updated

    @api_bp.route("/case-events", methods=["GET"])
    def _api_case_events():
        entity_type = (request.args.get("entity_type") or "").strip()
        if not entity_type:
            return _api_error("entity_type is required", 400)
        if entity_type not in ALLOWED_CASE_EVENT_TYPES:
            return _api_error("entity_type is invalid", 400)
        entity_id = (request.args.get("entity_id") or "").strip()
        if not entity_id:
            return _api_error("entity_id is required", 400)
        if not _is_valid_uuid(entity_id):
            return _api_error("entity_id is invalid", 400)
        limit, error = _parse_limit(
            request.args.get("limit"),
            default_limit=API_PAGE_LIMIT,
            max_limit=CASE_EVENTS_MAX_LIMIT,
        )
        if error:
            return error
        org_id = _api_org_id()
        rows = _fetch_rows(CASE_EVENTS_SQL, (org_id, entity_type, entity_id, limit))
        return {"data": rows, "meta": {"limit": limit}}

    @api_bp.route("/cases/<case_id>/export", methods=["GET"])
    def _api_case_export(case_id: str):
        if not case_export.export_enabled():
            return _api_error("export not enabled", 404)
        if not _is_valid_uuid(case_id):
            return _api_error("case_id is invalid", 400)
        org_id = _api_org_id()
        output_format = (request.args.get("format") or "json").strip().lower()
        include_zip = output_format == "zip"
        try:
            payload = case_export.export_case_packet(
                case_id=case_id, org_id=org_id, include_zip=include_zip
            )
        except Exception as exc:
            return _api_error(str(exc), 400)
        if include_zip:
            from flask import Response

            archive = payload.get("zip_bytes", b"")
            headers = {
                "Content-Type": "application/zip",
                "Content-Disposition": f'attachment; filename="case-{case_id}.zip"',
            }
            return Response(archive, headers=headers)
        return {"data": payload.get("packet"), "meta": {"format": "json"}}

    def register_http_routes(app: Flask) -> None:
        @app.route("/health", methods=["GET"])
        def _health() -> Dict[str, str]:
            return {"status": "ok"}

        app.config.setdefault("JSON_SORT_KEYS", False)
        app.register_blueprint(api_bp)

    def create_http_app() -> Flask:
        app = Flask(__name__)
        app.config["JSON_SORT_KEYS"] = False
        register_http_routes(app)
        return app
