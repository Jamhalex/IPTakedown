# ui/app.py
"""Local-only Lawyer Interface UI (Sergio Mode).
Clients-first UX with mandatory Online Infringement Search finalization.
"""

from __future__ import annotations

import hashlib
import html
import os
import json
import re
import uuid
import ipaddress
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlparse

from adapters.rate_limit import RateLimiter
from adapters.search_logging import SearchEvent, append_search_event
from adapters.search_provider import ProviderStatus, SearchResponse, SearchResult, get_search_provider
from engine import case_export, techlaw
from engine import hunter as automated_hunter
from engine import search_store as hunter_store
from ui import engine_client
from ui import view_models
from ui import search_playbooks

try:
    from flask import Flask, Response as FlaskResponse, redirect, request
    HAS_FLASK = True
except Exception:
    Flask = None
    FlaskResponse = None
    request = None
    redirect = None
    HAS_FLASK = False


# ─────────────────────────────────────────────────────────────
# Core helpers
# ─────────────────────────────────────────────────────────────

class SafeHtml(str):
    pass


class ResponseData:
    def __init__(
        self,
        body: str,
        status: int = 200,
        headers: Optional[List[Tuple[str, str]]] = None,
    ) -> None:
        self.body = body
        self.status = status
        self.headers = headers or [("Content-Type", "text/html; charset=utf-8")]


class TemplateRenderer:
    def __init__(self, template_dir: Path) -> None:
        self.template_dir = template_dir

    def render(self, name: str, context: Dict[str, Any]) -> str:
        path = self.template_dir / name
        template = path.read_text(encoding="utf-8")

        def replace(match: Any) -> str:
            key = match.group(1)
            value = context.get(key, "")
            if value is None:
                return ""
            if isinstance(value, SafeHtml):
                return str(value)
            return html.escape(str(value), quote=True)

        return _replace_placeholders(template, replace)


def _replace_placeholders(template: str, replace_fn: Any) -> str:
    out = []
    idx = 0
    while idx < len(template):
        start = template.find("{{", idx)
        if start == -1:
            out.append(template[idx:])
            break
        end = template.find("}}", start)
        if end == -1:
            out.append(template[idx:])
            break
        out.append(template[idx:start])
        key = template[start + 2 : end].strip()
        out.append(replace_fn(type("Match", (), {"group": lambda self, _: key})()))
        idx = end + 2
    return "".join(out)


def _mark_safe(value: str) -> SafeHtml:
    return SafeHtml(value)


ICONS: Dict[str, SafeHtml] = {
    "dashboard": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<rect x="3" y="3" width="7" height="7" rx="2"/>'
        '<rect x="14" y="3" width="7" height="7" rx="2"/>'
        '<rect x="3" y="14" width="7" height="7" rx="2"/>'
        '<rect x="14" y="14" width="7" height="7" rx="2"/>'
        "</svg>"
    ),
    "clients": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<circle cx="12" cy="8" r="4"/>'
        '<path d="M4 21c0-4 4-7 8-7s8 3 8 7"/>'
        "</svg>"
    ),
    "matters": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<path d="M3 7h7l2 2h9v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>'
        "</svg>"
    ),
    "cases": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<rect x="3" y="7" width="18" height="12" rx="2"/>'
        '<path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"/>'
        "</svg>"
    ),
    "evidence": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<rect x="4" y="11" width="16" height="10" rx="2"/>'
        '<path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
        "</svg>"
    ),
    "approvals": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<path d="M20 6L9 17l-5-5"/>'
        "</svg>"
    ),
    "alerts": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<path d="M18 8a6 6 0 10-12 0c0 7-3 7-3 7h18s-3 0-3-7"/>'
        '<path d="M13.7 21a2 2 0 01-3.4 0"/>'
        "</svg>"
    ),
    "help": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<circle cx="12" cy="12" r="10"/>'
        '<path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 2-3 4"/>'
        '<circle cx="12" cy="17" r="1"/>'
        "</svg>"
    ),
    "lock": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<rect x="4" y="11" width="16" height="10" rx="2"/>'
        '<path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
        "</svg>"
    ),
    "export": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<path d="M12 3v10"/>'
        '<path d="M8 7l4-4 4 4"/>'
        '<rect x="4" y="13" width="16" height="8" rx="2"/>'
        "</svg>"
    ),
    "approve": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M8.5 12.5l2.5 2.5 4.5-5"/>'
        "</svg>"
    ),
    "restore": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<path d="M3 12a9 9 0 1 0 3-6.7"/>'
        '<path d="M3 4v5h5"/>'
        "</svg>"
    ),
    "archive": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<rect x="3" y="4" width="18" height="4" rx="1"/>'
        '<path d="M5 8v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8"/>'
        '<path d="M10 12h4"/>'
        "</svg>"
    ),
    "shield": _mark_safe(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">'
        '<path d="M12 3l7 4v5c0 5-3.5 8-7 9-3.5-1-7-4-7-9V7l7-4z"/>'
        "</svg>"
    ),
}


def _icon(name: str) -> SafeHtml:
    return _mark_safe(ICONS.get(name, ""))


def _icon_span(name: str, wrapper_class: str = "btn-ico") -> SafeHtml:
    icon_html = _icon(name)
    if not icon_html:
        return _mark_safe("")
    return _mark_safe(f"<span class=\"{wrapper_class}\">{icon_html}</span>")


def _escape(value: str) -> str:
    return html.escape(value, quote=True)


def _form_value(form: Any, key: str) -> str:
    if not form:
        return ""
    value = form.get(key)
    if isinstance(value, list):
        return value[0] if value else ""
    return value or ""


def _template_renderer() -> TemplateRenderer:
    return TemplateRenderer(Path(__file__).resolve().parent / "templates")


def _base_context() -> Dict[str, Any]:
    base_root, data_dir, registry_dir = engine_client.get_base_paths()
    return {
        "base_root": base_root,
        "data_dir": data_dir,
        "registry_dir": registry_dir,
    }


def _rights_dir(data_dir: Path) -> Path:
    return hunter_store.get_rights_dir(data_dir)


def _json_path(data_dir: Path, filename: str) -> Path:
    rights_dir = _rights_dir(data_dir)
    return rights_dir / filename


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, IOError):
        return default
    if not text.strip():
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return default


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=True, indent=2), encoding="utf-8")


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _now_isoz() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _env_int(name: str, default: int) -> int:
    value = (os.environ.get(name) or "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


_SEARCH_RATE_LIMITER: Optional[RateLimiter] = None
_SEARCH_RATE_LIMITER_STATE: Optional[Path] = None


_MATTER_STATUSES = {"draft", "in_review", "open", "closed", "archived"}


def _case_export_org_id() -> str:
    return (
        os.environ.get("UI_ORG_ID")
        or os.environ.get("EXPORT_ORG_ID")
        or os.environ.get("TECHLAW_DEFAULT_ORG")
        or ""
    )


def _search_rate_limiter(data_dir: Path) -> RateLimiter:
    global _SEARCH_RATE_LIMITER
    global _SEARCH_RATE_LIMITER_STATE
    state_path = _rights_dir(data_dir) / "search_rl_state.json"
    if _SEARCH_RATE_LIMITER is None or _SEARCH_RATE_LIMITER_STATE != state_path:
        per_minute = _env_int("SEARCH_RATE_LIMIT_PER_MINUTE", 15)
        burst = _env_int("SEARCH_RATE_LIMIT_BURST", 5)
        refill_rate = max(0.1, per_minute) / 60.0
        _SEARCH_RATE_LIMITER = RateLimiter(
            capacity=max(1, burst),
            refill_rate=refill_rate,
            state_path=state_path,
        )
        _SEARCH_RATE_LIMITER_STATE = state_path
    return _SEARCH_RATE_LIMITER


def _search_provider_badge(status: ProviderStatus) -> str:
    tone = "badge-neutral"
    if status.enabled:
        tone = "badge-ok"
    elif status.provider in {"bing", "serpapi"}:
        tone = "badge-warn"
    reason = f" ({_escape(status.reason)})" if status.reason else ""
    label = _escape(status.label)
    return f"<span class=\"badge {tone}\">Search Provider: {label}{reason}</span>"


def _client_matches(record: Dict[str, Any], client_id: str) -> bool:
    return str(record.get("client_id") or record.get("id") or "") == client_id


def _locks_path(data_dir: Path) -> Path:
    return _rights_dir(data_dir) / "locks.jsonl"


def _review_tasks_path(data_dir: Path) -> Path:
    return _rights_dir(data_dir) / "review_tasks.jsonl"


def _append_lock_record(
    data_dir: Path,
    entity_type: str,
    entity_id: str,
    locked_by: str,
) -> Dict[str, Any]:
    record = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "locked_at": _now_iso(),
        "locked_by": locked_by,
    }
    hunter_store.append_jsonl(_locks_path(data_dir), record)
    return record


def _load_locks(
    data_dir: Path,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    path = _locks_path(data_dir)
    if not path.exists():
        return []
    records: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if entity_type and str(record.get("entity_type") or "") != entity_type:
            continue
        if entity_id and str(record.get("entity_id") or "") != entity_id:
            continue
        records.append(record)
    return records


def _latest_lock(
    data_dir: Path,
    entity_type: str,
    entity_id: str,
) -> Optional[Dict[str, Any]]:
    records = _load_locks(data_dir, entity_type=entity_type, entity_id=entity_id)
    if not records:
        return None
    return records[-1]


def _load_review_tasks(
    data_dir: Path,
    client_id: Optional[str] = None,
    run_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    path = _review_tasks_path(data_dir)
    if not path.exists():
        return []
    tasks: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if client_id and str(record.get("client_id") or "") != client_id:
            continue
        if run_id and str(record.get("run_id") or "") != run_id:
            continue
        tasks.append(record)
    return tasks


def _promotion_gate(client: Dict[str, Any], attorney_note: str) -> Tuple[bool, str]:
    if not client or not bool(client.get("standing_verified")):
        return False, "Standing no verificado."
    if len(attorney_note.strip()) < 20:
        return False, "La nota del abogado debe tener al menos 20 caracteres."
    return True, ""


def _append_audit_event(
    data_dir: Path,
    action: str,
    client_id: str,
    mode: str,
    before: Optional[Dict[str, Any]] = None,
    after: Optional[Dict[str, Any]] = None,
    counts: Optional[Dict[str, int]] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> None:
    log_path = data_dir / "audit.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    now = _now_iso()
    record = {
        "ts": now,
        "timestamp": now,
        "action": action,
        "client_id": client_id,
        "mode": mode,
        "by": "Sergio",
    }
    if counts:
        record["counts"] = counts
    if meta:
        record["meta"] = meta
    if before is not None:
        record["before"] = before
    if after is not None:
        record["after"] = after
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True, sort_keys=True))
        handle.write("\n")


def _clients_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "clients.json")


def _works_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "works.json")


def _hunts_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "hunts.json")


def _matters_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "matters.json")


def _findings_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "findings.json")


def _evidence_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "evidence.json")


def _checklists_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "checklists.json")


def _load_hunts(data_dir: Path) -> List[Dict[str, Any]]:
    payload = _load_json(_hunts_path(data_dir), [])
    if isinstance(payload, list):
        return list(payload)
    return []


def _write_hunts(data_dir: Path, hunts: List[Dict[str, Any]]) -> None:
    _write_json(_hunts_path(data_dir), hunts)

def _load_findings(data_dir: Path) -> List[Dict[str, Any]]:
    payload = _load_json(_findings_path(data_dir), [])
    if isinstance(payload, list):
        return list(payload)
    return []


def _write_findings(data_dir: Path, findings: List[Dict[str, Any]]) -> None:
    _write_json(_findings_path(data_dir), findings)


# Evidence JSON schema (append-only):
# evidence_id, client_id, matter_id?, case_id?, finding_id?,
# capture_type, source_url, archive_url?, file_path?, sha256?, size_bytes?, mime_type?,
# capture_note, captured_at, captured_by, state, locked_at?, locked_by?
def _load_evidence(data_dir: Path) -> List[Dict[str, Any]]:
    payload = _load_json(_evidence_path(data_dir), [])
    if isinstance(payload, list):
        return list(payload)
    return []


def _write_evidence(data_dir: Path, evidence: List[Dict[str, Any]]) -> None:
    _write_json(_evidence_path(data_dir), evidence)


def _load_checklists(data_dir: Path) -> List[Dict[str, Any]]:
    payload = _load_json(_checklists_path(data_dir), [])
    if isinstance(payload, list):
        return list(payload)
    return []


def _write_checklists(data_dir: Path, checklists: List[Dict[str, Any]]) -> None:
    _write_json(_checklists_path(data_dir), checklists)


def _normalize_evidence(raw: Dict[str, Any]) -> Dict[str, Any]:
    state = str(raw.get("state") or "unlocked")
    if state not in {"locked", "unlocked"}:
        state = "unlocked"
    return {
        "evidence_id": str(raw.get("evidence_id") or raw.get("id") or ""),
        "client_id": str(raw.get("client_id") or ""),
        "matter_id": str(raw.get("matter_id") or ""),
        "case_id": str(raw.get("case_id") or ""),
        "finding_id": str(raw.get("finding_id") or ""),
        "capture_type": raw.get("capture_type") or raw.get("evidence_type") or raw.get("type") or "",
        "source_url": raw.get("source_url") or raw.get("source") or raw.get("url") or raw.get("description") or "",
        "archive_url": raw.get("archive_url") or "",
        "file_path": raw.get("file_path") or raw.get("file") or "",
        "sha256": raw.get("sha256") or "",
        "size_bytes": raw.get("size_bytes") or raw.get("size") or "",
        "mime_type": raw.get("mime_type") or raw.get("mime") or "",
        "capture_note": raw.get("capture_note") or raw.get("notes") or "",
        "captured_at": raw.get("captured_at") or raw.get("created_at") or "",
        "captured_by": raw.get("captured_by") or raw.get("created_by") or "",
        "state": state,
        "locked_at": raw.get("locked_at") or "",
        "locked_by": raw.get("locked_by") or "",
    }

def _load_matters(data_dir: Path) -> List[Dict[str, Any]]:
    payload = _load_json(_matters_path(data_dir), [])
    if isinstance(payload, list):
        return list(payload)
    return []


def _write_matters(data_dir: Path, matters: List[Dict[str, Any]]) -> None:
    _write_json(_matters_path(data_dir), matters)


def _normalize_matter(raw: Dict[str, Any]) -> Dict[str, Any]:
    matter_id = str(raw.get("matter_id") or raw.get("id") or "")
    status = str(raw.get("status") or "draft")
    if status not in _MATTER_STATUSES:
        status = "draft"
    title = raw.get("title") or raw.get("description") or "Matter"
    opened_at = raw.get("opened_at") or raw.get("created_at") or ""
    updated_at = raw.get("updated_at") or raw.get("last_activity") or opened_at
    last_activity = raw.get("last_activity") or updated_at
    normalized = {
        "matter_id": matter_id,
        "client_id": str(raw.get("client_id") or ""),
        "title": title,
        "status": status,
        "opened_at": opened_at,
        "updated_at": updated_at,
        "last_activity": last_activity,
    }
    case_id = raw.get("case_id")
    if case_id:
        normalized["case_id"] = str(case_id)
    notes = raw.get("notes")
    if notes:
        normalized["notes"] = notes
    return normalized


def _authorities_path(data_dir: Path) -> Path:
    return _json_path(data_dir, "authorities.json")


# ─────────────────────────────────────────────────────────────
# Layout & navigation (CLIENTS FIRST)
# ─────────────────────────────────────────────────────────────

def _render_nav(current_path: str) -> SafeHtml:
    items = [
        ("dashboard", "Dashboard", "/"),
        ("clients", "Clientes", "/clients"),
        ("cases", "Casos", "/cases"),
        ("evidence", "Evidencia", "/evidence"),
        ("approvals", "Aprobaciones", "/approvals"),
        ("alerts", "Alertas", "/alerts"),
        ("help", "Ayuda", "/help"),
    ]
    links = []
    for icon_name, label, href in items:
        if href == "/":
            active = "active" if current_path == "/" else ""
        else:
            active = "active" if current_path.startswith(href) else ""
        icon_html = _icon(icon_name)
        links.append(
            f"<a class=\"nav-link {active}\" href=\"{href}\">"
            f"<span class=\"nav-ico\">{icon_html}</span>"
            f"<span class=\"nav-text\">{_escape(label)}</span>"
            "</a>"
        )
    return _mark_safe("".join(links))


def _render_user() -> SafeHtml:
    return _mark_safe(
        "<div class=\"user-pill\">"
        "<span class=\"user-dot\"></span>"
        "<span>Sergio</span>"
        "<span class=\"user-role\">Attorney</span>"
        "</div>"
    )


def _render_layout(
    title: str,
    subtitle: str,
    content_html: str,
    current_path: str,
    breadcrumbs: List[Tuple[str, Optional[str]]],
) -> str:
    nav_html = _render_nav(current_path)
    user_html = _render_user()
    crumbs = []
    for label, href in breadcrumbs:
        if href:
            crumbs.append(f"<a href=\"{href}\">{_escape(label)}</a>")
        else:
            crumbs.append(f"<span>{_escape(label)}</span>")
    breadcrumbs_html = _mark_safe(" / ".join(crumbs))
    return _template_renderer().render(
        "_layout.html",
        {
            "page_title": title,
            "page_subtitle": subtitle,
            "nav_html": nav_html,
            "user_html": user_html,
            "breadcrumbs_html": breadcrumbs_html,
            "content_html": _mark_safe(content_html),
        },
    )


def _status_badge(label: str, tone: str) -> str:
    return f"<span class=\"badge badge-{tone}\">{_escape(label)}</span>"


def _matter_status_label(value: str) -> str:
    mapping = {
        "draft": "Borrador",
        "in_review": "En revision",
        "open": "Abierto",
        "closed": "Cerrado",
        "archived": "Archivado",
    }
    return mapping.get(value, value.replace("_", " ").title())


def _matter_status_badge(status: str) -> str:
    tone = "neutral"
    if status in {"draft", "in_review"}:
        tone = "warn"
    elif status == "open":
        tone = "ok"
    return _status_badge(_matter_status_label(status), tone)


def _case_status_badge(status: str) -> str:
    tone = "neutral"
    if status in {"open"}:
        tone = "ok"
    elif status in {"hold"}:
        tone = "warn"
    elif status in {"closed", "archived"}:
        tone = "neutral"
    return _status_badge(status.replace("_", " ").title(), tone)


def _gate_status_badge(status: str) -> str:
    if status == "ok":
        return _status_badge("OK", "ok")
    if status == "blocked":
        return _status_badge("Blocked", "blocked")
    return _status_badge("Pending", "warn")


def _evidence_state_badge(state: str) -> str:
    normalized = str(state or "").lower()
    if normalized == "locked":
        return (
            "<span class=\"locked-badge\">"
            f"{_icon_span('shield')}"
            "<span>LOCKED</span>"
            "</span>"
        )
    return _status_badge("Unlocked", "warn")


_CHECKLIST_VERSION = "v1"
_GOOD_FAITH_ATTESTATIONS: List[Dict[str, str]] = [
    {"key": "reviewed_material", "text": "I have reviewed the alleged infringing material."},
    {"key": "good_faith_belief", "text": "I have a good-faith belief the use is not authorized."},
    {"key": "work_identification", "text": "The work identification is accurate to the best of my knowledge."},
    {"key": "misrepresentation_risk", "text": "I understand 17 U.S.C. §512(f) misrepresentation risk."},
    {"key": "attorney_review_required", "text": "I confirm attorney review is required prior to sending."},
]


def _latest_checklist(
    checklists: List[Dict[str, Any]],
    scope: str,
    scope_id: str,
    version: str = _CHECKLIST_VERSION,
) -> Optional[Dict[str, Any]]:
    if not scope_id:
        return None
    candidates = [
        item
        for item in checklists
        if str(item.get("scope") or "") == scope
        and str(item.get("scope_id") or "") == scope_id
        and str(item.get("version") or "") == version
    ]
    if not candidates:
        return None
    candidates.sort(
        key=lambda item: str(item.get("completed_at") or item.get("created_at") or ""),
        reverse=True,
    )
    return candidates[0]


def _checklist_is_complete(record: Optional[Dict[str, Any]]) -> bool:
    if not record:
        return False
    if not record.get("completed_at"):
        return False
    attestations = record.get("attestations") or []
    return all(item.get("checked") for item in attestations)


def _render_good_faith_checklist(
    scope: str,
    scope_id: str,
    client_id: str,
    record: Optional[Dict[str, Any]],
) -> str:
    completed = _checklist_is_complete(record)
    if completed:
        completed_at = _escape(record.get("completed_at") or "")
        completed_by = _escape(record.get("completed_by") or "")
        items = []
        for item in record.get("attestations") or []:
            items.append(
                "<div class=\"list-item\">"
                f"<span>{_escape(item.get('text') or '')}</span>"
                "<span class=\"badge badge-ok\">Yes</span>"
                "</div>"
            )
        return (
            "<div class=\"callout\">"
            f"<div><strong>Checklist completed</strong></div>"
            f"<div class=\"muted\">{completed_at} · {completed_by}</div>"
            "</div>"
            "<div class=\"list-stack\">"
            + "".join(items)
            + "</div>"
        )

    action = f"/checklists/{_escape(scope)}/{_escape(scope_id)}/complete"
    items = []
    for item in _GOOD_FAITH_ATTESTATIONS:
        key = item["key"]
        text = item["text"]
        items.append(
            "<label class=\"checklist-item\">"
            f"<input type=\"checkbox\" name=\"attest_{_escape(key)}\" required>"
            f"<span>{_escape(text)}</span>"
            "</label>"
        )
    return (
        f"<form class=\"panel-form\" method=\"post\" action=\"{action}\">"
        f"<input type=\"hidden\" name=\"scope\" value=\"{_escape(scope)}\">"
        f"<input type=\"hidden\" name=\"scope_id\" value=\"{_escape(scope_id)}\">"
        f"<input type=\"hidden\" name=\"client_id\" value=\"{_escape(client_id)}\">"
        "<input type=\"hidden\" name=\"completed_by\" value=\"Sergio\">"
        "<div class=\"muted\">Complete every attestation to proceed.</div>"
        + "".join(items)
        + "<button class=\"btn btn-primary\" type=\"submit\">Complete checklist</button>"
        "</form>"
    )


def _build_readiness(
    *,
    scope: str,
    scope_id: str,
    client_id: str,
    matter_exists: bool,
    matter_id: str = "",
    case_id: str = "",
    works: List[Dict[str, Any]],
    findings: List[Dict[str, Any]],
    evidence: List[Dict[str, Any]],
    checklist: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    missing: List[str] = []
    if not matter_exists:
        missing.append("Matter exists")

    work_count = len([w for w in works if str(w.get("client_id") or "") == client_id])
    if work_count < 1:
        missing.append("At least 1 Work attached")

    findings_for_scope = _filter_findings_for_scope(
        findings,
        client_id=client_id,
        matter_id=matter_id if scope == "matter" else matter_id,
        case_id=case_id if scope == "case" else case_id,
    )
    if len(findings_for_scope) < 1:
        missing.append("At least 1 Finding recorded")

    finding_ids = {str(item.get("finding_id") or "") for item in findings_for_scope if item.get("finding_id")}
    locked_evidence_count = len(
        [
            item
            for item in evidence
            if str(item.get("finding_id") or "") in finding_ids
            and str(item.get("state") or "").lower() == "locked"
        ]
    )
    if locked_evidence_count < 1:
        missing.append("At least 1 locked Evidence linked to a finding")

    if not _checklist_is_complete(checklist):
        missing.append("Good-faith checklist completed")

    return {
        "ready": not missing,
        "missing": missing,
        "work_count": work_count,
        "finding_count": len(findings_for_scope),
        "locked_evidence_count": locked_evidence_count,
    }


def _filter_findings_for_scope(
    findings: List[Dict[str, Any]],
    *,
    client_id: str,
    matter_id: str = "",
    case_id: str = "",
) -> List[Dict[str, Any]]:
    scoped: List[Dict[str, Any]] = []
    for item in findings:
        if matter_id and str(item.get("matter_id") or "") == matter_id:
            scoped.append(item)
            continue
        if case_id and str(item.get("case_id") or "") == case_id:
            scoped.append(item)
            continue
        if not matter_id and not case_id and str(item.get("client_id") or "") == client_id:
            scoped.append(item)
            continue
        if str(item.get("client_id") or "") == client_id and not (item.get("matter_id") or item.get("case_id")):
            scoped.append(item)
    return scoped


def _evidence_counts_by_finding(evidence: List[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    counts: Dict[str, Dict[str, int]] = {}
    for item in evidence:
        finding_id = str(item.get("finding_id") or "")
        if not finding_id:
            continue
        entry = counts.setdefault(finding_id, {"total": 0, "locked": 0})
        entry["total"] += 1
        if str(item.get("state") or "").lower() == "locked":
            entry["locked"] += 1
    return counts


def _build_decision_gates_html(
    case_id: str, case: Optional[Dict[str, Any]], state: Dict[str, Any]
) -> str:
    def _decision_gate_row(label: str, status: str, tooltip: str) -> str:
        return (
            "<div class=\"gate-item\">"
            f"<div class=\"gate-label\">{_escape(label)}"
            f"<span class=\"gate-help\" title=\"{_escape(tooltip)}\">?</span>"
            "</div>"
            f"<div class=\"gate-status\">{_gate_status_badge(status)}</div>"
            "</div>"
        )

    # Read-only gate rendering: reflects current system state without triggering actions.
    case_data = case or {}
    decisions = case_data.get("decisions") or {}
    standing_value = str(decisions.get("standing") or "")
    good_faith_value = str(decisions.get("good_faith") or "")
    lower_standing = standing_value.lower()
    lower_good_faith = good_faith_value.lower()

    def _decision_state(value: str) -> str:
        if value in {"verified", "approved", "yes", "true", "confirmed"}:
            return "ok"
        if value in {"rejected", "no", "false", "blocked"}:
            return "blocked"
        return "pending"

    standing_status = _decision_state(lower_standing)
    good_faith_status = _decision_state(lower_good_faith)

    evidence_items = [item for item in state.get("evidence", []) if item.get("case_id") == case_id]
    if evidence_items:
        locked = all(str(item.get("state") or "").lower() in {"final", "locked"} for item in evidence_items)
        evidence_status = "ok" if locked else "pending"
    else:
        evidence_status = "blocked"

    approval_state = str(case_data.get("approval_state") or "")
    if approval_state == "approved":
        approval_status = "ok"
    elif approval_state == "pending":
        approval_status = "pending"
    else:
        approval_status = "blocked"

    case_status = str(case_data.get("status") or "")
    if case_status in {"sent", "actioned"}:
        notice_sent_status = "ok"
    elif case_status in {"approved"}:
        notice_sent_status = "pending"
    else:
        notice_sent_status = "blocked"

    counter_notice_status = "pending"
    if case_data.get("counter_notice_id") or case_data.get("counter_notice_received"):
        counter_notice_status = "ok"

    alert_items = [item for item in state.get("alerts", []) if item.get("case_id") == case_id]
    reinstatement_status = "ok" if alert_items else "pending"

    gates_rows = [
        _decision_gate_row(
            "Standing verified",
            standing_status,
            "Indica si la titularidad/standing fue verificada por el equipo legal.",
        ),
        _decision_gate_row(
            "Good-faith review completed",
            good_faith_status,
            "Revision de good-faith documentada antes de cualquier accion.",
        ),
        _decision_gate_row(
            "Evidence locked",
            evidence_status,
            "Evidencia final y bloqueada (no editable) antes de avanzar.",
        ),
        _decision_gate_row(
            "Attorney approval recorded",
            approval_status,
            "Aprobacion legal registrada para continuar el flujo.",
        ),
        _decision_gate_row(
            "Notice sent",
            notice_sent_status,
            "Estado de envio manual del aviso (no automatico).",
        ),
        _decision_gate_row(
            "Counter-notice received",
            counter_notice_status,
            "Registro de contraaviso recibido del proveedor/usuario.",
        ),
        _decision_gate_row(
            "Reinstatement deadline tracked",
            reinstatement_status,
            "Deadline de restauracion/response registrado en alertas.",
        ),
    ]
    return "<div class=\"gate-list\">" + "".join(gates_rows) + "</div>"


def _button_link(label: str, href: str, tone: str = "primary") -> str:
    return f"<a class=\"btn btn-{tone}\" href=\"{href}\">{_escape(label)}</a>"


def _button_link_icon(label: str, href: str, icon_name: str, tone: str = "primary") -> str:
    return (
        f"<a class=\"btn btn-{tone}\" href=\"{href}\">"
        f"{_icon_span(icon_name)}{_escape(label)}</a>"
    )


def _button_action(label: str, tone: str = "primary") -> str:
    return f"<button class=\"btn btn-{tone}\" type=\"submit\">{_escape(label)}</button>"


def _flash(tone: str, title: str, detail: str) -> str:
    return _template_renderer().render(
        "_flash.html",
        {"tone": tone, "title": title, "detail": detail},
    )


def _generate_client_id(clients: List[Dict[str, Any]]) -> str:
    existing_ids = {str(c.get("client_id") or "") for c in clients}
    while True:
        candidate = f"client-{uuid.uuid4().hex[:8]}"
        if candidate not in existing_ids:
            return candidate


def _generate_work_id(works: List[Dict[str, Any]]) -> str:
    existing_ids = {str(w.get("work_id") or "") for w in works}
    while True:
        candidate = f"work-{uuid.uuid4().hex[:8]}"
        if candidate not in existing_ids:
            return candidate


def _find_matter_index(matters: List[Dict[str, Any]], matter_id: str) -> Optional[int]:
    for idx, record in enumerate(matters):
        if str(record.get("matter_id") or record.get("id") or "") == matter_id:
            return idx
    return None


def _parse_identifiers(value: str) -> List[str]:
    if not value:
        return []
    parts = re.split(r"[,\n\r]+", value)
    return [part.strip() for part in parts if part.strip()]


def _normalize_hunt_mode(value: str) -> str:
    value = (value or "").strip().lower()
    if value == "manual":
        return "manual"
    return "default"


def _find_active_hunt_index(hunts: List[Dict[str, Any]], client_id: str) -> Optional[int]:
    for idx in range(len(hunts) - 1, -1, -1):
        hunt = hunts[idx]
        if str(hunt.get("client_id") or "") != client_id:
            continue
        if hunt.get("completed_at"):
            continue
        return idx
    return None


def _find_hunt_index_by_id(hunts: List[Dict[str, Any]], hunt_id: str) -> Optional[int]:
    if not hunt_id:
        return None
    for idx, hunt in enumerate(hunts):
        if str(hunt.get("hunt_id") or "") == hunt_id:
            return idx
    return None


def _normalize_target_sites(targets: List[str]) -> List[str]:
    sites: List[str] = []
    for target in targets:
        value = str(target or "").strip()
        if not value:
            continue
        if value.startswith("site:"):
            value = value[5:]
        parsed = urlparse(value if "://" in value else f"//{value}")
        site = parsed.netloc or parsed.path
        site = site.split("/")[0]
        site = site.split(":")[0]
        if site.startswith("www."):
            site = site[4:]
        if site and site not in sites:
            sites.append(site)
    return sites


def _get_client_work_titles(
    works: List[Dict[str, Any]], client_id: str, limit: int = 4
) -> List[str]:
    titles: List[str] = []
    for work in works:
        if str(work.get("client_id") or "") != client_id:
            continue
        title = str(work.get("title") or "").strip()
        if not title or title in titles:
            continue
        titles.append(title)
        if len(titles) >= limit:
            break
    return titles


def _extract_filename(reference_url: str) -> str:
    if not reference_url:
        return ""
    parsed = urlparse(reference_url)
    filename = os.path.basename(parsed.path or "")
    if not filename:
        return ""
    if re.search(r"\.[A-Za-z0-9]{2,5}$", filename):
        return filename
    return ""


def _work_context(work: Dict[str, Any], client_name: str) -> Dict[str, str]:
    reference_url = str(work.get("reference_url") or "")
    artist = (
        str(work.get("artist") or "")
        or str(work.get("creator") or "")
        or str(work.get("author") or "")
    )
    return {
        "title": str(work.get("title") or "").strip(),
        "client": (client_name or "").strip(),
        "artist": artist.strip(),
        "filename": _extract_filename(reference_url),
        "usco": str(work.get("usco_reg_no") or "").strip(),
        "ref_url": reference_url.strip(),
    }


def _generate_suggested_queries(
    client_name: str,
    works: List[Dict[str, Any]],
    targets: List[str],
    max_queries: int = 12,
) -> Tuple[List[str], List[Dict[str, Any]], List[str], List[str]]:
    queries: List[str] = []
    meta: List[Dict[str, Any]] = []
    seen: set[str] = set()
    name = (client_name or "").strip() or "client"

    def add(query: str, meta_item: Dict[str, Any]) -> None:
        if len(queries) >= max_queries:
            return
        value = " ".join(query.split())
        if not value:
            return
        key = value.lower()
        if key in seen:
            return
        seen.add(key)
        queries.append(value)
        meta.append(meta_item)

    work_titles = []
    for work in works:
        title = str(work.get("title") or "").strip()
        if title and title not in work_titles:
            work_titles.append(title)
        if len(work_titles) >= 4:
            break
    for title in work_titles:
        add(
            f"\"{title}\" \"{name}\"",
            {"query": f"\"{title}\" \"{name}\"", "source": "baseline", "generated_by": "baseline"},
        )

    add(
        f"\"{name}\" infringement",
        {"query": f"\"{name}\" infringement", "source": "baseline", "generated_by": "baseline"},
    )
    add(
        f"\"{name}\" unauthorized use",
        {"query": f"\"{name}\" unauthorized use", "source": "baseline", "generated_by": "baseline"},
    )
    add(
        f"\"{name}\" copyright",
        {"query": f"\"{name}\" copyright", "source": "baseline", "generated_by": "baseline"},
    )

    for title in work_titles:
        add(
            f"\"{title}\" download",
            {"query": f"\"{title}\" download", "source": "baseline", "generated_by": "baseline"},
        )

    sites = _normalize_target_sites(targets)
    for site in sites:
        if work_titles:
            add(
                f"site:{site} \"{work_titles[0]}\" \"{name}\"",
                {
                    "query": f"site:{site} \"{work_titles[0]}\" \"{name}\"",
                    "source": "baseline",
                    "generated_by": "baseline",
                },
            )
            if len(work_titles) > 1:
                add(
                    f"site:{site} \"{work_titles[1]}\" \"{name}\"",
                    {
                        "query": f"site:{site} \"{work_titles[1]}\" \"{name}\"",
                        "source": "baseline",
                        "generated_by": "baseline",
                    },
                )
        else:
            add(
                f"site:{site} \"{name}\"",
                {"query": f"site:{site} \"{name}\"", "source": "baseline", "generated_by": "baseline"},
            )

    if len(queries) < 6:
        for title in work_titles:
            add(
                f"\"{title}\" \"{name}\" piracy",
                {
                    "query": f"\"{title}\" \"{name}\" piracy",
                    "source": "baseline",
                    "generated_by": "baseline",
                },
            )
            if len(queries) >= 6:
                break

    if len(queries) < 6:
        add(
            f"\"{name}\" DMCA",
            {"query": f"\"{name}\" DMCA", "source": "baseline", "generated_by": "baseline"},
        )
        add(
            f"\"{name}\" takedown",
            {"query": f"\"{name}\" takedown", "source": "baseline", "generated_by": "baseline"},
        )
        add(
            f"\"{name}\" piracy",
            {"query": f"\"{name}\" piracy", "source": "baseline", "generated_by": "baseline"},
        )

    playbook_ids: List[str] = []
    playbook_hints: List[str] = []
    work_limit = 3
    for work in works[:work_limit]:
        work_type = str(work.get("type") or "").strip().lower()
        if not work_type:
            continue
        for playbook in search_playbooks.match_playbooks(work_type):
            playbook_id = str(playbook.get("playbook_id") or "")
            playbook_version = str(playbook.get("version") or "")
            context = _work_context(work, name)
            for query in search_playbooks.render_queries(playbook, context):
                add(
                    query,
                    {
                        "query": query,
                        "source": "playbook",
                        "generated_by": "playbook",
                        "playbook_id": playbook_id,
                        "playbook_version": playbook_version,
                        "work_id": str(work.get("work_id") or ""),
                    },
                )
            hint = search_playbooks.playbook_manual_hint(playbook)
            if hint and hint not in playbook_hints:
                playbook_hints.append(hint)
            if playbook_id and playbook_id not in playbook_ids:
                playbook_ids.append(playbook_id)

    return queries, meta, playbook_ids, playbook_hints


def _build_hunt_record(
    client_id: str,
    mode: str,
    prompt: str,
    targets: List[str],
    suggested_queries: List[str],
    suggested_query_meta: List[Dict[str, Any]],
    suggested_query_playbooks: List[str],
    suggested_query_hints: List[str],
    now: str,
) -> Dict[str, Any]:
    return {
        "hunt_id": str(uuid.uuid4()),
        "client_id": client_id,
        "mode": mode,
        "prompt": prompt,
        "targets": list(targets),
        "suggested_queries": list(suggested_queries),
        "suggested_query_meta": list(suggested_query_meta),
        "suggested_query_playbooks": list(suggested_query_playbooks),
        "suggested_query_hints": list(suggested_query_hints),
        "findings": [],
        "created_at": now,
        "updated_at": now,
    }


def _is_safe_url(value: str) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        return False
    if not parsed.netloc:
        return False
    host = parsed.hostname or ""
    if not host:
        return False
    try:
        ip_addr = ipaddress.ip_address(host)
    except ValueError:
        return True
    if ip_addr.is_private or ip_addr.is_loopback or ip_addr.is_link_local:
        return False
    if ip_addr.is_reserved or ip_addr.is_multicast:
        return False
    return True


def _is_valid_url(value: str) -> bool:
    return _is_safe_url(value)


def _extract_domain(value: str) -> str:
    try:
        parsed = urlparse(value)
    except Exception:
        return ""
    host = parsed.hostname or ""
    return host.lower()


def _summarize_search_results(results: List[SearchResult]) -> Dict[str, Any]:
    domains = [domain for domain in (_extract_domain(r.url) for r in results) if domain]
    top_domains = [item for item, _count in Counter(domains).most_common(5)]
    return {"number_of_results": len(results), "top_domains": top_domains}


def _render_suggested_queries_html(
    queries: List[str],
    client_id: str,
    hunt_id: str,
    targets_value: str,
    provider_status: ProviderStatus,
) -> str:
    if not queries:
        return "<div class=\"empty-state\">No suggested queries yet.</div>"
    items = []
    for query in queries:
        escaped = _escape(query)
        search_href = "https://www.google.com/search?" + urlencode({"q": query})
        provider_disabled = not provider_status.enabled
        if provider_disabled:
            provider_title = _escape(provider_status.reason) if provider_status.reason else "Provider disabled"
        else:
            provider_title = "Provider enabled"
        provider_button_attrs = "disabled" if provider_disabled else ""
        items.append(
            "<div class=\"list-item\">"
            f"<span>{escaped}</span>"
            "<div class=\"action-row\">"
            f"<button class=\"btn btn-secondary\" type=\"button\" data-copy=\"{escaped}\">Copy</button>"
            f"<a class=\"btn btn-ghost\" href=\"{_escape(search_href)}\" target=\"_blank\" rel=\"noreferrer\">Open Search</a>"
            f"<form class=\"inline-form\" method=\"post\" action=\"/clients/{_escape(client_id)}/hunt/search\">"
            f"<input type=\"hidden\" name=\"query\" value=\"{escaped}\">"
            f"<input type=\"hidden\" name=\"hunt_id\" value=\"{_escape(hunt_id)}\">"
            f"<input type=\"hidden\" name=\"targets\" value=\"{_escape(targets_value)}\">"
            f"<button class=\"btn btn-primary\" type=\"submit\" {provider_button_attrs} title=\"{provider_title}\">Run provider search</button>"
            "</form>"
            "</div>"
            "</div>"
        )
    return "<div class=\"list-stack\">" + "".join(items) + "</div>"


def _render_findings_html(
    findings: List[Dict[str, Any]],
    *,
    client_id: str,
    evidence_counts: Optional[Dict[str, Dict[str, int]]] = None,
    return_path: str = "",
) -> str:
    if not findings:
        return "<div class=\"empty-state\">No findings recorded yet.</div>"
    items = []
    counts = evidence_counts or {}
    for finding in findings:
        finding_id = str(finding.get("finding_id") or "")
        url = _escape(str(finding.get("url") or ""))
        note = str(finding.get("note") or "")
        added_at = str(finding.get("added_at") or "")
        capture_href = ""
        if finding_id:
            query = urlencode({"return": return_path}) if return_path else ""
            suffix = f"?{query}" if query else ""
            capture_href = (
                f"/clients/{_escape(client_id)}/hunt/finding/{_escape(finding_id)}/evidence/new{suffix}"
            )
        note_html = f"<div class=\"muted\">{_escape(note)}</div>" if note else ""
        added_html = f"<div class=\"muted\">{_escape(added_at)}</div>" if added_at else ""
        count = counts.get(finding_id, {"locked": 0, "total": 0})
        count_html = (
            f"<div class=\"muted\">Locked evidence: {count.get('locked', 0)}"
            f" / {count.get('total', 0)}</div>"
        )
        capture_html = (
            f"<a class=\"btn btn-ghost\" href=\"{capture_href}\">Capture evidence</a>"
            if capture_href
            else "<span class=\"muted\">Capture unavailable</span>"
        )
        items.append(
            "<div class=\"list-item\">"
            "<div>"
            f"<div>{url}</div>"
            f"{note_html}"
            f"{added_html}"
            f"{count_html}"
            "</div>"
            f"{capture_html}"
            "</div>"
        )
    return "<div class=\"list-stack\">" + "".join(items) + "</div>"


def _select_evidence_target(client_id: str) -> Optional[Dict[str, str]]:
    state, _clients_raw, _works_raw = _load_ui_state()
    matters = [m for m in state.get("matters", []) if m.get("client_id") == client_id]
    cases = [c for c in state.get("cases", []) if c.get("client_id") == client_id]

    if matters:
        matters.sort(key=lambda item: str(item.get("opened_at") or ""), reverse=True)
        matter = matters[0]
        matter_id = str(matter.get("matter_id") or "")
        label = f"Matter: {matter.get('description') or 'Matter'}"
        return {"href": f"/matters/{_escape(matter_id)}#evidence", "label": label}

    if cases:
        cases.sort(key=lambda item: str(item.get("opened_at") or item.get("deadline") or ""), reverse=True)
        case = cases[0]
        case_id = str(case.get("case_id") or "")
        label = f"Case: {case.get('title') or 'Case'}"
        return {"href": f"/cases/{_escape(case_id)}#evidence", "label": label}

    return None


def _resolve_latest_scope_for_client(data_dir: Path, client_id: str) -> Dict[str, str]:
    matters = [m for m in _load_matters(data_dir) if str(m.get("client_id") or "") == client_id]
    if matters:
        matters.sort(
            key=lambda item: str(item.get("last_activity") or item.get("updated_at") or item.get("opened_at") or ""),
            reverse=True,
        )
        matter = matters[0]
        return {
            "matter_id": str(matter.get("matter_id") or ""),
            "case_id": str(matter.get("case_id") or ""),
        }
    state, _clients_raw, _works_raw = _load_ui_state()
    cases = [c for c in state.get("cases", []) if str(c.get("client_id") or "") == client_id]
    if cases:
        cases.sort(
            key=lambda item: str(item.get("last_activity") or item.get("next_deadline") or ""),
            reverse=True,
        )
        case = cases[0]
        return {"matter_id": "", "case_id": str(case.get("case_id") or "")}
    return {"matter_id": "", "case_id": ""}


def _ensure_finding_ids(
    data_dir: Path,
    client_id: str,
    hunt: Optional[Dict[str, Any]],
    findings: List[Dict[str, Any]],
) -> None:
    if not hunt or not findings:
        return
    updated = False
    findings_store = _load_findings(data_dir)
    existing_ids = {str(item.get("finding_id") or "") for item in findings_store}
    scope = _resolve_latest_scope_for_client(data_dir, client_id)
    for item in findings:
        if item.get("finding_id"):
            continue
        finding_id = str(uuid.uuid4())
        item["finding_id"] = finding_id
        item["client_id"] = client_id
        item.setdefault("matter_id", scope.get("matter_id") or "")
        item.setdefault("case_id", scope.get("case_id") or "")
        record = {
            "finding_id": finding_id,
            "client_id": client_id,
            "matter_id": item.get("matter_id") or "",
            "case_id": item.get("case_id") or "",
            "url": item.get("url") or "",
            "note": item.get("note") or "",
            "source": item.get("search_provider") or item.get("provider") or "manual",
            "added_at": item.get("added_at") or _now_iso(),
            "added_by": item.get("added_by") or "Sergio",
            "search_event_id": item.get("search_event_id") or None,
            "search_rank": item.get("search_rank") or None,
            "provider": item.get("provider") or item.get("search_provider") or None,
        }
        if record["finding_id"] not in existing_ids:
            findings_store.append(record)
            existing_ids.add(record["finding_id"])
        updated = True
    if updated:
        hunt["findings"] = findings
        hunt["updated_at"] = _now_iso()
        hunts = _load_hunts(data_dir)
        idx = _find_hunt_index_by_id(hunts, str(hunt.get("hunt_id") or ""))
        if idx is not None:
            hunts[idx] = hunt
            _write_hunts(data_dir, hunts)
        _write_findings(data_dir, findings_store)


def _render_provider_results_section(
    client_id: str,
    hunt_id: str,
    provider_status: ProviderStatus,
    response: Optional[SearchResponse] = None,
    event_id: Optional[str] = None,
    message: Optional[str] = None,
    default_mode_hidden: str = "",
) -> str:
    if response is None and not message:
        return ""

    advisory = (
        "<div class=\"callout callout-warn\">"
        "Results are advisory only. No automated web calls are performed to listed URLs. "
        "Evidence capture requires explicit action."
        "</div>"
    )
    summary_lines = []
    if response:
        summary_lines.append(f"<div class=\"muted\">Query: {_escape(response.query)}</div>")
        summary_lines.append(
            f"<div class=\"muted\">Requested: {_escape(response.requested_at)}</div>"
        )
    if event_id:
        summary_lines.append(f"<div class=\"muted\">Search event: {_escape(event_id)}</div>")
    summary_html = "".join(summary_lines)

    alert_lines = []
    message_text = message or (response.message if response else "")
    if message_text:
        alert_lines.append(
            f"<div class=\"callout callout-warn\">{_escape(message_text)}</div>"
        )
    alert_html = "".join(alert_lines)

    rows = []
    results = response.results if response else []
    for result in results:
        if not _is_valid_url(result.url):
            continue
        title = _escape(result.title or result.url)
        url = _escape(result.url)
        domain = _escape(_extract_domain(result.url) or result.source or "")
        snippet = _escape(result.snippet or "")
        note = ""
        if event_id:
            provider_label = provider_status.label
            note = (
                f"From {provider_label} search event {event_id} rank {result.rank}"
            )
        action_form = (
            "<form class=\"inline-form\" method=\"post\" "
            f"action=\"/clients/{_escape(client_id)}/hunt/finding/add\">"
            f"<input type=\"hidden\" name=\"hunt_id\" value=\"{_escape(hunt_id)}\">"
            f"<input type=\"hidden\" name=\"url\" value=\"{url}\">"
            f"<input type=\"hidden\" name=\"note\" value=\"{_escape(note)}\">"
            f"<input type=\"hidden\" name=\"search_event_id\" value=\"{_escape(event_id or '')}\">"
            f"<input type=\"hidden\" name=\"search_rank\" value=\"{_escape(str(result.rank))}\">"
            f"<input type=\"hidden\" name=\"provider\" value=\"{_escape(provider_status.provider)}\">"
            "<button class=\"btn btn-secondary\" type=\"submit\">Add as finding</button>"
            "</form>"
        )
        rows.append(
            "<div class=\"table-row\">"
            f"<span>{_escape(str(result.rank))}</span>"
            f"<span><a class=\"table-link\" href=\"{url}\" target=\"_blank\" rel=\"noreferrer\">{title}</a></span>"
            f"<span>{domain or '--'}</span>"
            f"<span>{snippet or '--'}</span>"
            f"<span>{action_form}</span>"
            "</div>"
        )

    if rows:
        body_html = "".join(rows)
        table_html = (
            "<div class=\"table-scroll\">"
            "<div class=\"table table-5\">"
            "<div class=\"table-row table-header\">"
            "<span>Rank</span>"
            "<span>Title</span>"
            "<span>Domain</span>"
            "<span>Snippet</span>"
            "<span>Action</span>"
            "</div>"
            f"<div class=\"table-body\">{body_html}</div>"
            "</div>"
            "</div>"
        )
    else:
        table_html = "<div class=\"empty-state\">No provider results yet.</div>"

    panel_class = f"panel {default_mode_hidden}".strip()
    return (
        f"<section class=\"{panel_class}\" data-hunt-mode=\"default\">"
        "<h3>Provider Results</h3>"
        f"{advisory}"
        f"{summary_html}"
        f"{alert_html}"
        f"{table_html}"
        "</section>"
    )


def _render_hunt_report(report: Optional[Dict[str, Any]], client_id: str = "") -> SafeHtml:
    if not report:
        return _mark_safe("")
    disclaimer = report.get("disclaimer") or automated_hunter.ADVISORY_DISCLAIMER
    run_id = _escape(str(report.get("run_id") or ""))
    created_at = _escape(str(report.get("created_at") or ""))
    provider = _escape(str(report.get("provider") or ""))
    region = _escape(str(report.get("region") or ""))
    safe = _escape(str(report.get("safe") or ""))
    query_count = _escape(str(report.get("query_count") or "0"))
    result_count = _escape(str(report.get("result_count") or "0"))
    candidate_count = _escape(str(report.get("candidate_count") or "0"))
    domains = report.get("top_domains") or []
    domains_html = "".join(
        f"<span class=\"tag-badge\">{_escape(domain)}</span>" for domain in domains
    ) or "<span class=\"muted\">None</span>"
    error_items = ""
    errors = report.get("errors") or []
    if errors:
        error_items = "".join(f"<li>{_escape(str(item))}</li>" for item in errors)
        error_items = (
            "<div class=\"callout callout-warn\">"
            "<strong>Run notes</strong>"
            f"<ul>{error_items}</ul>"
            "</div>"
        )
    locked = bool(report.get("locked"))
    lock_badge = ""
    lock_action_html = ""
    locked_at = _escape(str(report.get("locked_at") or ""))
    locked_by = _escape(str(report.get("locked_by") or ""))
    panel_class = "panel report-panel"
    if locked:
        panel_class = "panel report-panel is-locked"
        lock_badge = (
            "<div class=\"locked-badge\">"
            f"{_icon_span('shield')}LOCKED</div>"
        )
    elif run_id:
        lock_action_html = (
            f"<form class=\"inline-form\" method=\"post\" action=\"/hunt/{run_id}/lock\">"
            f"<input type=\"hidden\" name=\"client_id\" value=\"{_escape(client_id)}\">"
            "<button class=\"btn btn-ghost\" type=\"submit\">"
            f"{_icon_span('lock')}Lock run</button>"
            "</form>"
        )
    lock_meta_html = ""
    if locked_at:
        lock_meta_html = (
            f"<div class=\"muted\">Locked at: {locked_at} by {locked_by or '--'}</div>"
        )
    html = (
        f"<section class=\"{panel_class}\">"
        "<div class=\"section-header\">"
        "<h3>Automated Hunt Report</h3>"
        f"{lock_badge}"
        "</div>"
        f"<div class=\"disclaimer-callout\">{_escape(disclaimer)}</div>"
        f"{error_items}"
        f"<div class=\"muted\">Run ID: {run_id or '--'}</div>"
        f"<div class=\"muted\">Executed: {created_at or '--'}</div>"
        f"<div class=\"muted\">Provider: {provider or '--'} (region {region or '--'}, safe {safe or '--'})</div>"
        f"<div class=\"muted\">Queries: {query_count} · Results: {result_count} · Candidates: {candidate_count}</div>"
        f"{lock_meta_html}"
        f"{lock_action_html}"
        "<div class=\"muted\">Top domains:</div>"
        f"<div>{domains_html}</div>"
        "</section>"
    )
    return _mark_safe(html)


def _render_candidate_table(candidates: Optional[List[Dict[str, Any]]], client_id: str = "") -> SafeHtml:
    if not candidates:
        return _mark_safe("")
    sorted_candidates = sorted(
        candidates,
        key=lambda item: (-int(item.get("score") or 0), int(item.get("rank") or 9999)),
    )[:25]
    rows = []
    for candidate in sorted_candidates:
        url = str(candidate.get("url") or "")
        if not _is_valid_url(url):
            continue
        title = _escape(str(candidate.get("title") or url))
        url_html = _escape(url)
        tags = candidate.get("tags") or []
        tags_html = "".join(
            f"<span class=\"tag-badge\">{_escape(str(tag))}</span>" for tag in tags
        ) or "--"
        risk_flags = candidate.get("risk_flags") or []
        risk_html = "".join(
            f"<span class=\"tag-badge\">{_escape(str(flag))}</span>" for flag in risk_flags
        ) or "--"
        score = _escape(str(candidate.get("score") or "0"))
        rank = _escape(str(candidate.get("rank") or "--"))
        run_id = _escape(str(candidate.get("run_id") or ""))
        candidate_id = _escape(str(candidate.get("finding_id") or ""))
        promote_form = (
            f"<form class=\"panel-form\" method=\"post\" action=\"/clients/{_escape(client_id)}/hunt/promote\">"
            f"<input type=\"hidden\" name=\"run_id\" value=\"{run_id}\">"
            f"<input type=\"hidden\" name=\"candidate_id\" value=\"{candidate_id}\">"
            f"<input type=\"hidden\" name=\"url\" value=\"{url_html}\">"
            "<textarea name=\"attorney_note\" rows=\"2\" "
            "placeholder=\"Attorney note (min 20 chars)\"></textarea>"
            "<div></div>"
            "<button class=\"btn btn-secondary\" type=\"submit\">Promote to review</button>"
            "</form>"
        )
        rows.append(
            "<div class=\"table-row\">"
            f"<span>{rank}</span>"
            f"<span>{title}</span>"
            f"<span><a class=\"table-link\" href=\"{url_html}\" target=\"_blank\" rel=\"noreferrer\">{url_html}</a></span>"
            f"<span>{tags_html}</span>"
            f"<span>{risk_html}</span>"
            f"<span>{score}</span>"
            f"<span>{promote_form}</span>"
            "</div>"
        )
    if not rows:
        return _mark_safe("")
    table_html = (
        "<div class=\"table-scroll\">"
        "<div class=\"table table-7\">"
        "<div class=\"table-row table-header\">"
        "<span>Rank</span>"
        "<span>Title</span>"
        "<span>URL</span>"
        "<span>Tags</span>"
        "<span>Risk flags</span>"
        "<span>Score</span>"
        "<span>Action</span>"
        "</div>"
        f"<div class=\"table-body\">{''.join(rows)}</div>"
        "</div>"
        "</div>"
    )
    html = (
        "<section class=\"panel candidate-table\">"
        "<h3>Candidate Findings</h3>"
        f"{table_html}"
        "</section>"
    )
    return _mark_safe(html)


def _render_hunt_tasks(tasks: Optional[List[Dict[str, Any]]]) -> SafeHtml:
    if not tasks:
        return _mark_safe("")
    rows = []
    for task in tasks[:20]:
        url = _escape(str(task.get("url") or ""))
        note = _escape(str(task.get("attorney_note") or ""))
        created_at = _escape(str(task.get("created_at") or ""))
        flags = task.get("flags") or []
        flags_html = "".join(
            f"<span class=\"tag-badge\">{_escape(str(flag))}</span>" for flag in flags
        ) or "--"
        rows.append(
            "<div class=\"table-row\">"
            f"<span>{created_at or '--'}</span>"
            f"<span><a class=\"table-link\" href=\"{url}\" target=\"_blank\" rel=\"noreferrer\">{url or '--'}</a></span>"
            f"<span>{flags_html}</span>"
            f"<span>{note or '--'}</span>"
            "</div>"
        )
    if not rows:
        return _mark_safe("")
    table_html = (
        "<div class=\"table-scroll\">"
        "<div class=\"table table-4\">"
        "<div class=\"table-row table-header\">"
        "<span>Created</span>"
        "<span>URL</span>"
        "<span>Flags</span>"
        "<span>Attorney note</span>"
        "</div>"
        f"<div class=\"table-body\">{''.join(rows)}</div>"
        "</div>"
        "</div>"
    )
    html = (
        "<section class=\"panel\">"
        "<h3>Review Tasks</h3>"
        f"{table_html}"
        "</section>"
    )
    return _mark_safe(html)


def _load_candidate_findings(data_dir: Path, run_id: str) -> List[Dict[str, Any]]:
    if not run_id:
        return []
    path = _rights_dir(data_dir) / "finding_candidates.jsonl"
    if not path.exists():
        return []
    records: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(record.get("run_id") or "") == run_id:
            if not record.get("risk_flags"):
                risk = automated_hunter.assess_candidate_risk(
                    str(record.get("url") or ""),
                    str(record.get("title") or ""),
                    str(record.get("snippet") or ""),
                )
                record = dict(record)
                record["risk_flags"] = risk["flags"]
                record["risk_level"] = risk["risk_level"]
            records.append(record)
    return records


def _hunt_report_from_run(
    run_record: Optional[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not run_record:
        return None
    stats = run_record.get("stats") or {}
    report = {
        "run_id": run_record.get("run_id"),
        "created_at": run_record.get("created_at"),
        "provider": run_record.get("provider"),
        "region": run_record.get("region"),
        "safe": run_record.get("safe"),
        "query_count": stats.get("queries", 0),
        "result_count": stats.get("results", 0),
        "candidate_count": stats.get("candidates", 0),
        "top_domains": automated_hunter.top_domains(candidates),
        "disclaimer": run_record.get("advisory_disclaimer") or automated_hunter.ADVISORY_DISCLAIMER,
        "status": run_record.get("status"),
        "errors": run_record.get("errors") or [],
    }
    return report


def _render_hunt_status_panel(
    provider_info: Dict[str, Any],
    latest_run: Optional[Dict[str, Any]],
    has_key: bool,
) -> SafeHtml:
    provider = _escape(str(provider_info.get("provider") or "none"))
    key_label = "yes" if has_key else "no"
    last_run_id = ""
    last_run_time = ""
    last_run_status = ""
    if latest_run:
        last_run_id = str(latest_run.get("run_id") or "")
        last_run_time = str(latest_run.get("created_at") or "")
        last_run_status = str(latest_run.get("status") or "")
    last_run_display = "None"
    if last_run_id or last_run_time or last_run_status:
        parts = [part for part in [last_run_id, last_run_time, last_run_status] if part]
        last_run_display = " • ".join([_escape(part) for part in parts]) if parts else "None"
    banner_html = ""
    if latest_run and str(latest_run.get("status") or "") == "manual_only":
        banner_html = (
            "<div class=\"callout callout-warn\">"
            "Search disabled (SEARCH_PROVIDER=none or missing SERPAPI_API_KEY). "
            "Manual-only run recorded."
            "</div>"
        )
    html = (
        "<section class=\"panel\">"
        "<h3>Search Status</h3>"
        "<div class=\"kv-grid\">"
        "<div class=\"kv-card\">"
        "<div class=\"kv-title\">Provider</div>"
        f"<div class=\"kv-value\">{provider}</div>"
        "</div>"
        "<div class=\"kv-card\">"
        "<div class=\"kv-title\">Key configured</div>"
        f"<div class=\"kv-value\">{key_label}</div>"
        "</div>"
        "<div class=\"kv-card\">"
        "<div class=\"kv-title\">Last run</div>"
        f"<div class=\"kv-value\">{last_run_display}</div>"
        "</div>"
        "</div>"
        f"{banner_html}"
        "</section>"
    )
    return _mark_safe(html)


def _count_candidates_for_run(data_dir: Path, run_id: str) -> int:
    if not run_id:
        return 0
    path = _rights_dir(data_dir) / "finding_candidates.jsonl"
    if not path.exists():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(record.get("run_id") or "") == run_id:
            count += 1
    return count


def _search_run_summaries(data_dir: Path, client_id: str, limit: int = 3) -> List[Dict[str, Any]]:
    path = _rights_dir(data_dir) / "search_runs.jsonl"
    if not path.exists():
        return []
    runs: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(record.get("client_id") or "") == client_id:
            runs.append(record)
    runs.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    summaries = []
    for record in runs[:limit]:
        stats = record.get("stats") or {}
        summaries.append(
            {
                "run_id": record.get("run_id"),
                "created_at": record.get("created_at"),
                "provider": record.get("provider"),
                "region": record.get("region"),
                "safe": record.get("safe"),
                "query_count": stats.get("queries", 0),
                "result_count": stats.get("results", 0),
                "candidate_count": stats.get("candidates", 0),
                "status": record.get("status"),
            }
        )
    return summaries


def _find_run_by_id(data_dir: Path, run_id: str) -> Optional[Dict[str, Any]]:
    if not run_id:
        return None
    path = _rights_dir(data_dir) / "search_runs.jsonl"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(record.get("run_id") or "") == run_id:
            return record
    return None


def _clients_flash_from_query(value: Optional[str]) -> Optional[Dict[str, str]]:
    if value == "work_added":
        return {
            "tone": "ok",
            "title": "Work added",
            "detail": "The work details were recorded.",
        }
    if value == "client_created":
        return {
            "tone": "ok",
            "title": "Cliente registrado",
            "detail": "Cliente creado y disponible para gestion.",
        }
    if value == "client_archived":
        return {
            "tone": "ok",
            "title": "Cliente archivado",
            "detail": "El cliente se ha archivado en el registro local.",
        }
    if value == "client_purged":
        return {
            "tone": "warn",
            "title": "Cliente purgado",
            "detail": "Se elimino el cliente y sus registros locales asociados.",
        }
    if value == "client_purge_denied":
        return {
            "tone": "warn",
            "title": "Confirmacion requerida",
            "detail": "El texto de confirmacion no coincide. No se elimino nada.",
        }
    if value == "client_restored":
        return {
            "tone": "ok",
            "title": "Cliente restaurado",
            "detail": "Cliente restaurado (activo).",
        }
    return None


def _hunt_flash_from_query(value: Optional[str]) -> Optional[Dict[str, str]]:
    if value == "hunt_saved":
        return {
            "tone": "ok",
            "title": "Hunt saved",
            "detail": "Busqueda registrada. Puedes agregar hallazgos o completar la busqueda.",
        }
    if value == "finding_added":
        return {
            "tone": "ok",
            "title": "Finding added",
            "detail": "El hallazgo se agrego al registro de busqueda.",
        }
    if value == "hunt_completed":
        return {
            "tone": "ok",
            "title": "Hunt completed",
            "detail": "Busqueda finalizada y cliente activado.",
        }
    if value == "hunt_invalid_url":
        return {
            "tone": "warn",
            "title": "Invalid URL",
            "detail": "El URL debe comenzar con http:// o https://.",
        }
    if value == "hunt_missing":
        return {
            "tone": "warn",
            "title": "No active hunt",
            "detail": "Guarda la busqueda antes de agregar hallazgos o completar.",
        }
    return None


def _matters_flash_from_query(value: Optional[str]) -> Optional[Dict[str, str]]:
    if value == "matter_created":
        return {
            "tone": "ok",
            "title": "Matter creado",
            "detail": "El matter se registro correctamente.",
        }
    if value == "matter_updated":
        return {
            "tone": "ok",
            "title": "Matter actualizado",
            "detail": "Los cambios fueron guardados.",
        }
    if value == "matter_exported":
        return {
            "tone": "ok",
            "title": "Export generado",
            "detail": "El bundle de exportacion esta listo.",
        }
    if value == "matter_invalid":
        return {
            "tone": "warn",
            "title": "Datos invalidos",
            "detail": "Verifica el cliente y los campos obligatorios.",
        }
    if value == "matter_case_created":
        return {
            "tone": "ok",
            "title": "Case creado",
            "detail": "El case legal fue generado y vinculado al matter.",
        }
    if value == "matter_case_failed":
        return {
            "tone": "warn",
            "title": "Case no disponible",
            "detail": "No se pudo crear el case legal. Verifica la base de datos.",
        }
    if value == "evidence_added":
        return {
            "tone": "ok",
            "title": "Evidencia registrada",
            "detail": "La evidencia se agrego al matter.",
        }
    if value == "evidence_invalid":
        return {
            "tone": "warn",
            "title": "Evidencia incompleta",
            "detail": "Ingresa tipo y URL/descripcion.",
        }
    if value == "evidence_locked":
        return {
            "tone": "ok",
            "title": "Evidencia bloqueada",
            "detail": "La evidencia ahora es inmutable.",
        }
    if value == "checklist_saved":
        return {
            "tone": "ok",
            "title": "Checklist completada",
            "detail": "Las atestaciones fueron registradas.",
        }
    if value == "checklist_incomplete":
        return {
            "tone": "warn",
            "title": "Checklist incompleta",
            "detail": "Debes confirmar todas las atestaciones.",
        }
    return None


def _cases_flash_from_query(value: Optional[str]) -> Optional[Dict[str, str]]:
    if value == "case_exported":
        return {
            "tone": "ok",
            "title": "Export generado",
            "detail": "El paquete legal se genero correctamente.",
        }
    if value == "case_export_failed":
        return {
            "tone": "warn",
            "title": "Export fallido",
            "detail": "No se pudo generar el export legal.",
        }
    if value == "evidence_added":
        return {
            "tone": "ok",
            "title": "Evidencia registrada",
            "detail": "La evidencia se agrego al caso.",
        }
    if value == "evidence_invalid":
        return {
            "tone": "warn",
            "title": "Evidencia incompleta",
            "detail": "Ingresa tipo y URL/descripcion.",
        }
    if value == "evidence_locked":
        return {
            "tone": "ok",
            "title": "Evidencia bloqueada",
            "detail": "La evidencia ahora es inmutable.",
        }
    if value == "checklist_saved":
        return {
            "tone": "ok",
            "title": "Checklist completada",
            "detail": "Las atestaciones fueron registradas.",
        }
    if value == "checklist_incomplete":
        return {
            "tone": "warn",
            "title": "Checklist incompleta",
            "detail": "Debes confirmar todas las atestaciones.",
        }
    return None


def _clients_list_href(query: str, show_archived: bool) -> str:
    params: Dict[str, str] = {}
    if query:
        params["q"] = query
    if show_archived:
        params["show_archived"] = "1"
    if not params:
        return "/clients"
    return f"/clients?{urlencode(params)}"


def _load_ui_state() -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    clients = _load_json(_clients_path(data_dir), [])
    works = _load_json(_works_path(data_dir), [])
    matters = _load_json(_matters_path(data_dir), [])
    state = view_models.build_ui_state(clients, works, matters)
    return state, clients, works


def _render_dashboard() -> ResponseData:
    state, _clients_raw, _works_raw = _load_ui_state()
    clients = state["clients"]
    stats = state["stats"]

    def _recent_key(record: Dict[str, Any]) -> str:
        return str(
            record.get("updated_at")
            or record.get("last_activity")
            or record.get("created_at")
            or ""
        )

    recent_clients = list(clients)
    recent_clients.sort(key=_recent_key, reverse=True)

    stat_cards = []
    stat_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\">"
        "<span>Clientes activos</span>"
        "</div>"
        f"<div class=\"stat-value\">{stats['active_clients']}</div>"
        "<div class=\"stat-note\">Clientes con gestion activa.</div>"
        "</div>"
    )
    stat_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\"><span>Revision legal</span></div>"
        f"<div class=\"stat-value\">{stats['review_cases']}</div>"
        "<div class=\"stat-note\">Pendientes de decision.</div>"
        "</div>"
    )
    stat_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\"><span>Plazos</span></div>"
        f"<div class=\"stat-value\">{stats['deadlines_overdue']}</div>"
        f"<div class=\"stat-note\">{stats['deadlines_upcoming']} proximos</div>"
        "</div>"
    )
    export_disabled = "" if stats["exports_enabled"] else " is-disabled"
    export_badge = "" if stats["exports_enabled"] else _status_badge("Disabled", "warn")
    stat_cards.append(
        f"<div class=\"stat-card{export_disabled}\">"
        "<div class=\"stat-header\">"
        "<span>Exportes</span>"
        f"{export_badge}"
        "</div>"
        f"<div class=\"stat-value\">{stats['exports_ready']}</div>"
        "<div class=\"stat-note\">Expedientes listos.</div>"
        "</div>"
    )

    rows = []
    for client in recent_clients[:6]:
        cid = client.get("client_id") or client.get("id") or ""
        status = str(client.get("status") or "")
        if status == "active":
            status_label = "Activo"
            status_tone = "ok"
        elif status == "archived":
            status_label = "Archivado"
            status_tone = "neutral"
        else:
            status_label = "Borrador"
            status_tone = "warn"
        created_at = _escape(client.get("created_at") or "")
        last_activity = _escape(client.get("last_activity") or client.get("updated_at") or "")
        rows.append(
            "<div class=\"table-row\">"
            f"<span><a href=\"/clients/{_escape(cid)}\">{_escape(client.get('name') or '')}</a></span>"
            f"<span>{_escape(client.get('client_type') or '')}</span>"
            f"<span>{_status_badge(status_label, status_tone)}</span>"
            f"<span>{created_at or '--'}</span>"
            f"<span>{last_activity or '--'}</span>"
            "</div>"
        )

    recent_clients_rows = "".join(rows)
    recent_empty_html = ""
    if not recent_clients_rows:
        recent_empty_html = (
            "<div class=\"callout callout-warn\">"
            "No hay clientes registrados aun. Registra un cliente para iniciar."
            "</div>"
        )
        recent_clients_rows = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin clientes.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    recent_table_html = (
        f"{recent_empty_html}"
        "<div class=\"table-scroll\">"
        "<div class=\"table table-5\">"
        "<div class=\"table-row table-header\">"
        "<span>Cliente</span>"
        "<span>Tipo</span>"
        "<span>Estado</span>"
        "<span>Creado</span>"
        "<span>Ultima actividad</span>"
        "</div>"
        f"<div class=\"table-body\">{recent_clients_rows}</div>"
        "</div>"
        "</div>"
    )

    content = _template_renderer().render(
        "dashboard.html",
        {
            "primary_cta_href": "/clients/new",
            "primary_cta_label": "+ Registrar nuevo cliente",
            "dashboard_cards_html": _mark_safe("".join(stat_cards)),
            "recent_clients_table_html": _mark_safe(recent_table_html),
        },
    )

    body = _render_layout(
        "Dashboard",
        "Vista general client-centric del sistema.",
        content,
        "/",
        [("Dashboard", None)],
    )
    return ResponseData(body)


def _render_clients_list(
    query: str = "",
    flash: Optional[Dict[str, str]] = None,
    show_archived: bool = False,
) -> ResponseData:
    state, _clients_raw, _works_raw = _load_ui_state()
    clients = state["clients"]

    filtered = clients
    if not show_archived:
        filtered = [client for client in filtered if str(client.get("status") or "") != "archived"]
    if query:
        needle = query.lower()
        filtered = [
            client
            for client in filtered
            if needle in str(client.get("name") or "").lower()
            or needle in str(client.get("client_id") or "").lower()
        ]

    filtered.sort(key=lambda record: (record.get("name") or "").lower())

    rows = []
    for client in filtered:
        cid = str(client.get("client_id") or client.get("id") or "")
        status = str(client.get("status") or "")
        if status == "active":
            badge_html = (
                "<span class=\"badge badge-ok\">ACTIVE"
                "<span class=\"sr-only\">Activo</span>"
                "</span>"
            )
        elif status == "archived":
            badge_html = _status_badge("ARCHIVED", "neutral")
        else:
            badge_html = _status_badge("Borrador", "warn")
        created_at = _escape(client.get("created_at") or "")
        last_activity = _escape(client.get("last_activity") or client.get("updated_at") or "")
        rows.append(
            "<a class=\"table-row table-link\" href=\"/clients/{cid}\">"
            "<span>{name}</span>"
            "<span>{client_type}</span>"
            "<span>{badge}</span>"
            "<span>{created_at}</span>"
            "<span>{last_activity}</span>"
            "</a>".format(
                cid=_escape(cid),
                name=_escape(client.get("name") or ""),
                client_type=_escape(client.get("client_type") or ""),
                created_at=created_at or "--",
                last_activity=last_activity or "--",
                badge=badge_html,
            )
        )

    client_rows = "".join(rows)
    empty_state_html = ""
    if not client_rows:
        empty_state_html = (
            "<div class=\"callout callout-warn callout-stack\">"
            "<div>No hay clientes registrados aun. Registra un cliente para iniciar.</div>"
            f"{_button_link('+ Registrar nuevo cliente', '/clients/new', 'primary')}"
            "</div>"
        )

    if show_archived:
        toggle_label = "Hide archived"
        toggle_href = _clients_list_href(query, show_archived=False)
        show_archived_input_html = "<input type=\"hidden\" name=\"show_archived\" value=\"1\">"
    else:
        toggle_label = "Show archived"
        toggle_href = _clients_list_href(query, show_archived=True)
        show_archived_input_html = ""

    content = _template_renderer().render(
        "clients.html",
        {
            "clients_rows_html": _mark_safe(client_rows),
            "empty_state_html": _mark_safe(empty_state_html),
            "new_client_button_html": _mark_safe(
                _button_link("+ Registrar nuevo cliente", "/clients/new")
            ),
            "archived_toggle_html": _mark_safe(_button_link(toggle_label, toggle_href, "ghost")),
            "show_archived_input_html": _mark_safe(show_archived_input_html),
            "query": query,
        },
    )
    flash_html = _flash(**flash) if flash else ""
    if flash_html:
        content = f"{flash_html}{content}"

    body = _render_layout(
        "Clientes",
        "Clientes, obras protegidas y autoridad asociada.",
        content,
        "/clients",
        [("Dashboard", "/"), ("Clientes", None)],
    )
    return ResponseData(body)


def _render_client_new(
    flash: Optional[Dict[str, str]] = None,
    form_values: Optional[Dict[str, str]] = None,
) -> ResponseData:
    flash_html = _flash(**flash) if flash else ""
    required_notice_html = (
        "<div class=\"callout callout-warn\">"
        "Completar la busqueda en linea es requerido para activar este cliente."
        "</div>"
    )
    values = form_values or {}
    client_type = values.get("client_type", "empresa")
    content = _template_renderer().render(
        "client_new.html",
        {
            "flash_html": _mark_safe(flash_html),
            "required_notice_html": _mark_safe(required_notice_html),
            "name_value": values.get("name", ""),
            "client_type_value": client_type,
            "client_type_selected_firma": "selected" if client_type == "firma" else "",
            "client_type_selected_empresa": "selected" if client_type == "empresa" else "",
            "client_type_selected_individuo": "selected" if client_type == "individuo" else "",
            "jurisdiction_value": values.get("jurisdiction", "US_DMCA"),
            "contact_email_value": values.get("contact_email", ""),
            "notes_value": values.get("notes", ""),
        },
    )
    body = _render_layout(
        "Registrar Cliente",
        "Registro inicial con enfoque en cumplimiento DMCA.",
        content,
        "/clients/new",
        [("Clientes", "/clients"), ("Registrar Nuevo", None)],
    )
    return ResponseData(body)


def _handle_client_create(form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    name = _form_value(form, "name").strip()
    client_type = _form_value(form, "client_type").strip() or "empresa"
    jurisdiction = _form_value(form, "jurisdiction").strip() or "US_DMCA"
    contact_email = _form_value(form, "contact_email").strip()
    notes = _form_value(form, "notes").strip()
    client_id = _form_value(form, "client_id").strip()

    if not name:
        return _render_client_new(
            {"tone": "warn", "title": "Nombre requerido", "detail": "Ingresa el nombre del cliente."},
            {
                "name": name,
                "client_type": client_type,
                "jurisdiction": jurisdiction,
                "contact_email": contact_email,
                "notes": notes,
            },
        )

    clients = _load_json(_clients_path(data_dir), [])
    if client_id and any(_client_matches(item, client_id) for item in clients):
        return _render_client_new(
            {"tone": "warn", "title": "Client ID tomado", "detail": "Elige otro identificador."},
            {
                "name": name,
                "client_type": client_type,
                "jurisdiction": jurisdiction,
                "contact_email": contact_email,
                "notes": notes,
            },
        )

    if not client_id:
        client_id = str(uuid.uuid4())

    now = _now_iso()

    payload = {
        "id": client_id,
        "client_id": client_id,
        "name": name,
        "type": client_type,
        "contact_info": {"email": contact_email},
        "contact_email": contact_email,
        "client_type": client_type,
        "jurisdiction": jurisdiction,
        "notes": notes,
        "status": "active",
        "applicable_law": jurisdiction,
        "hunt_completed": True,
        "standing_verified": False,
        "standing_note": "",
        "standing_verified_at": "",
        "created_at": now,
        "updated_at": now,
        "last_activity": now,
    }

    clients.append(payload)
    _write_json(_clients_path(data_dir), clients)
    return ResponseData(
        "", status=302, headers=[("Location", f"/clients/{client_id}?flash=client_created")]
    )


def _handle_client_standing_update(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    standing_verified = _form_value(form, "standing_verified").strip().lower() in {"1", "true", "yes", "on"}
    standing_note = _form_value(form, "standing_note").strip()

    clients = _load_json(_clients_path(data_dir), [])
    updated = False
    now = _now_iso()
    for record in clients:
        if _client_matches(record, client_id):
            record["standing_verified"] = standing_verified
            record["standing_note"] = standing_note
            record["standing_verified_at"] = now if standing_verified else ""
            record["updated_at"] = now
            updated = True
            break

    if not updated:
        return ResponseData("Client not found", status=404)

    _write_json(_clients_path(data_dir), clients)
    flash = {
        "tone": "ok",
        "title": "Standing updated",
        "detail": "Standing status saved.",
    }
    return _render_client_detail(client_id, flash=flash)


def _render_client_detail(
    client_id: str,
    flash: Optional[Dict[str, str]] = None,
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    state, clients_raw, works = _load_ui_state()
    client = next((c for c in clients_raw if _client_matches(c, client_id)), None)

    if not client:
        return ResponseData("Client not found", status=404)

    client_works = [
        work for work in works if str(work.get("client_id") or "") == client_id
    ]

    work_rows = []
    for work in client_works:
        title = _escape(work.get("title") or "Untitled")
        work_type = _escape(work.get("type") or "")
        identifiers = " ".join(_escape(value) for value in work.get("identifiers") or [])
        work_rows.append(
            "<div class=\"table-row\">"
            f"<span>{title}</span>"
            f"<span>{work_type}</span>"
            f"<span>{identifiers}</span>"
            "</div>"
        )

    status = str(client.get("status") or "draft")
    if status == "active":
        status_label = "Activo"
        badge_tone = "ok"
    elif status == "archived":
        status_label = "Archivado"
        badge_tone = "neutral"
    else:
        status_label = "Borrador"
        badge_tone = "warn"
    type_badge = _status_badge(str(client.get("client_type") or "empresa"), "ok")
    jurisdiction_badge = _status_badge(
        str(client.get("jurisdiction") or client.get("applicable_law") or "US_DMCA"),
        "warn",
    )

    registration_note = ""
    archived_banner_html = ""
    restore_form_html = ""
    archive_panel_class = ""
    if status == "archived":
        archived_banner_html = (
            "<div class=\"banner banner-archived\">"
            "Cliente archivado. No aparecera como activo. Puedes restaurarlo."
            "</div>"
        )
        restore_form_html = (
            f"<form class=\"inline-form\" method=\"post\" action=\"/clients/{_escape(client_id)}/restore\">"
            "<button class=\"btn btn-primary\" type=\"submit\">Restore client</button>"
            "</form>"
        )
        archive_panel_class = "hidden"
    elif status != "active":
        registration_note = (
            "<div class=\"callout callout-warn\">"
            "Este cliente no esta activo. Completa la busqueda en linea para finalizar."
            "</div>"
        )

    flash_html = _flash(**flash) if flash else ""
    client_cases = [case for case in state["cases"] if case.get("client_id") == client_id]
    deadlines = [
        alert for alert in state["alerts"] if alert.get("client_name") == client.get("name")
    ]
    alerts = deadlines[:3]
    matters_raw = _load_matters(data_dir)
    client_matters_raw = [
        matter for matter in matters_raw if str(matter.get("client_id") or "") == client_id
    ]
    client_matters = [_normalize_matter(matter) for matter in client_matters_raw]
    client_matters.sort(
        key=lambda item: str(item.get("last_activity") or item.get("updated_at") or ""),
        reverse=True,
    )

    def _simple_list(items: List[Dict[str, Any]], empty: str) -> str:
        if not items:
            return f"<div class=\"empty-state\">{_escape(empty)}</div>"
        lines = []
        for item in items:
            lines.append(
                "<div class=\"list-item\">"
                f"<span>{_escape(item.get('label') or item.get('title') or 'Item')}</span>"
                f"<span class=\"muted\">{_escape(item.get('due_date') or item.get('last_activity') or '')}</span>"
                "</div>"
            )
        return "".join(lines)

    deadlines_html = _simple_list(deadlines[:3], "Sin plazos pendientes.")
    alerts_html = _simple_list(alerts, "Sin alertas recientes.")

    if not client_cases:
        open_cases_html = "<div class=\"empty-state\">Sin casos registrados.</div>"
    else:
        rows = []
        for case in client_cases[:4]:
            rows.append(
                "<div class=\"list-item\">"
                f"<a href=\"/cases/{_escape(case.get('case_id') or '')}\">{_escape(case.get('title') or '')}</a>"
                f"<span class=\"muted\">{_escape(case.get('status') or '')}</span>"
                "</div>"
            )
        open_cases_html = "".join(rows)

    matters_table_rows = []
    for matter in client_matters:
        matter_id = _escape(matter.get("matter_id") or "")
        status = str(matter.get("status") or "draft")
        matters_table_rows.append(
            "<div class=\"table-row\">"
            f"<span><a href=\"/matters/{matter_id}\">{_escape(matter.get('title') or '')}</a></span>"
            f"<span>{_matter_status_badge(status)}</span>"
            f"<span>{_escape(matter.get('opened_at') or '') or '--'}</span>"
            f"<span>{_escape(matter.get('last_activity') or '') or '--'}</span>"
            "</div>"
        )

    matters_rows_html = "".join(matters_table_rows)
    matters_empty_html = ""
    if not matters_rows_html:
        matters_empty_html = (
            "<div class=\"callout callout-warn callout-stack\">"
            "<div>No hay matters registrados para este cliente.</div>"
            f"{_button_link('+ New matter', f'/matters/new?client_id={_escape(client_id)}', 'primary')}"
            "</div>"
        )
        matters_rows_html = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin matters.</span>"
            "<span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    matters_table_html = (
        f"{matters_empty_html}"
        "<div class=\"table-scroll\">"
        "<div class=\"table table-4\">"
        "<div class=\"table-row table-header\">"
        "<span>Matter</span>"
        "<span>Estado</span>"
        "<span>Inicio</span>"
        "<span>Ultima actividad</span>"
        "</div>"
        f"<div class=\"table-body\">{matters_rows_html}</div>"
        "</div>"
        "</div>"
    )

    stats_cards = []
    stats_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\"><span>Matters</span></div>"
        f"<div class=\"stat-value\">{len(client_matters)}</div>"
        "<div class=\"stat-note\">Incidencias activas.</div>"
        "</div>"
    )
    stats_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\"><span>Obras</span></div>"
        f"<div class=\"stat-value\">{len(client_works)}</div>"
        "<div class=\"stat-note\">Activos en inventario.</div>"
        "</div>"
    )
    stats_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\"><span>Casos</span></div>"
        f"<div class=\"stat-value\">{len(client_cases)}</div>"
        "<div class=\"stat-note\">Casos en seguimiento.</div>"
        "</div>"
    )
    stats_cards.append(
        "<div class=\"stat-card\">"
        "<div class=\"stat-header\"><span>Alertas</span></div>"
        f"<div class=\"stat-value\">{len(deadlines)}</div>"
        "<div class=\"stat-note\">Deadlines abiertos.</div>"
        "</div>"
    )

    standing_verified = bool(client.get("standing_verified"))
    standing_checked = "checked" if standing_verified else ""
    standing_note = _escape(str(client.get("standing_note") or ""))
    standing_status_html = (
        "<div class=\"callout\">Standing verified.</div>"
        if standing_verified
        else "<div class=\"callout callout-warn\">Standing not verified.</div>"
    )
    standing_panel_html = (
        "<section class=\"panel\">"
        "<h3>Standing verification</h3>"
        "<p class=\"muted\">Standing verified is required before promoting candidates.</p>"
        f"{standing_status_html}"
        f"<form class=\"panel-form\" method=\"post\" action=\"/clients/{_escape(client_id)}/standing\">"
        "<label>"
        f"<input type=\"checkbox\" name=\"standing_verified\" value=\"1\" {standing_checked}>"
        "Standing verified (required before promoting candidates)"
        "</label>"
        "<label for=\"standing_note\">Standing note / doc ref</label>"
        f"<input id=\"standing_note\" name=\"standing_note\" type=\"text\" value=\"{standing_note}\" "
        "placeholder=\"Engagement letter ref or proof\">"
        "<div></div>"
        "<button class=\"btn btn-secondary\" type=\"submit\">Save standing</button>"
        "</form>"
        "</section>"
    )

    search_activity_html = "<section class=\"panel\"><h3>Search activity</h3>"
    latest_run = hunter_store.load_latest_run_for_client(client_id, data_dir)
    if latest_run:
        run_id = _escape(str(latest_run.get("run_id") or ""))
        created_at = _escape(str(latest_run.get("created_at") or ""))
        stats = latest_run.get("stats") or {}
        candidate_count = stats.get("candidates", 0) or _count_candidates_for_run(data_dir, run_id)
        lock_record = _latest_lock(data_dir, "search_run", str(latest_run.get("run_id") or ""))
        lock_badge = ""
        if lock_record:
            lock_badge = (
                "<span class=\"locked-badge\">"
                f"{_icon_span('shield')}LOCKED</span>"
            )
        search_activity_html += (
            f"<div class=\"muted\">Latest run: {run_id}</div>"
            f"<div class=\"muted\">Executed: {created_at}</div>"
            f"<div class=\"muted\">Candidates: {candidate_count}</div>"
            f"{lock_badge}"
            f"<div class=\"action-row\">"
            f"<a class=\"btn btn-ghost\" href=\"/clients/{_escape(client_id)}/hunt\">View hunt</a>"
            "</div>"
        )
    else:
        search_activity_html += "<div class=\"empty-state\">No search runs yet.</div>"
    search_activity_html += "</section>"

    content = _template_renderer().render(
        "client_detail.html",
        {
            "flash_html": _mark_safe(flash_html),
            "archived_banner_html": _mark_safe(archived_banner_html),
            "client_name": client.get("name"),
            "client_id": client_id,
            "contact_email": _escape(
                client.get("contact_email")
                or (client.get("contact_info") or {}).get("email")
                or ""
            ),
            "status_badge_html": _mark_safe(_status_badge(status_label, badge_tone)),
            "status_value": status,
            "type_badge_html": _mark_safe(type_badge),
            "jurisdiction_badge_html": _mark_safe(jurisdiction_badge),
            "registration_note_html": _mark_safe(registration_note),
            "restore_form_html": _mark_safe(restore_form_html),
            "archive_panel_class": archive_panel_class,
            "client_stats_cards_html": _mark_safe("".join(stats_cards)),
            "deadlines_html": _mark_safe(deadlines_html),
            "alerts_html": _mark_safe(alerts_html),
            "cases_html": _mark_safe(open_cases_html),
            "matters_table_html": _mark_safe(matters_table_html),
            "new_matter_href": f"/matters/new?client_id={client_id}",
            "works_rows_html": _mark_safe("".join(work_rows) or "<div class=\"empty-state\">Sin obras registradas.</div>"),
            "status_label": status_label,
            "web_hunter_url": f"/clients/{client_id}/hunt",
            "add_work_action": "/clients/action/add-work",
            "standing_panel_html": _mark_safe(standing_panel_html),
            "search_activity_html": _mark_safe(search_activity_html),
            "new_case_button_html": _mark_safe(
                "<button class=\"btn btn-secondary\" type=\"button\" disabled "
                "title=\"Coming soon\">+ Crear caso</button>"
            ),
        },
    )

    body = _render_layout(
        "Cliente",
        "Perfil del cliente y seguimiento.",
        content,
        f"/clients/{client_id}",
        [("Clientes", "/clients"), (client.get("name"), None)],
    )
    return ResponseData(body)


def _render_client_hunt(
    client_id: str,
    flash: Optional[Dict[str, str]] = None,
    provider_results: Optional[SearchResponse] = None,
    provider_event_id: Optional[str] = None,
    provider_message: Optional[str] = None,
    provider_status: Optional[ProviderStatus] = None,
    hunt_report: Optional[Dict[str, Any]] = None,
    hunt_candidates: Optional[List[Dict[str, Any]]] = None,
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    clients = _load_json(_clients_path(data_dir), [])
    client = next((c for c in clients if _client_matches(c, client_id)), None)

    if not client:
        return ResponseData("Client not found", status=404)

    hunts = _load_hunts(data_dir)
    hunt_index = _find_active_hunt_index(hunts, client_id)
    hunt = hunts[hunt_index] if hunt_index is not None else None
    hunt_id = hunt.get("hunt_id") if hunt else ""
    hunt_mode = _normalize_hunt_mode(str(hunt.get("mode") or "") if hunt else "default")
    default_mode_hidden = "" if hunt_mode == "default" else "hidden"
    prompt_value = str(hunt.get("prompt") or "") if hunt else ""
    raw_targets = hunt.get("targets") if hunt else []
    targets = raw_targets if isinstance(raw_targets, list) else _parse_identifiers(str(raw_targets))
    targets_value = ", ".join([str(target) for target in targets if str(target).strip()])
    findings = hunt.get("findings") if hunt else []
    if not isinstance(findings, list):
        findings = []
    _ensure_finding_ids(data_dir, client_id, hunt, findings)

    works = _load_json(_works_path(data_dir), [])
    client_works = [work for work in works if str(work.get("client_id") or "") == client_id]
    suggested_queries: List[str] = []
    suggested_query_meta: List[Dict[str, Any]] = []
    playbook_ids: List[str] = []
    playbook_hints: List[str] = []
    if hunt_mode == "default":
        if hunt:
            suggested_queries = list(hunt.get("suggested_queries") or [])
            suggested_query_meta = list(hunt.get("suggested_query_meta") or [])
            playbook_ids = list(hunt.get("suggested_query_playbooks") or [])
            playbook_hints = list(hunt.get("suggested_query_hints") or [])
        if not suggested_queries:
            (
                suggested_queries,
                suggested_query_meta,
                playbook_ids,
                playbook_hints,
            ) = _generate_suggested_queries(client.get("name") or "", client_works, targets)
            if hunt:
                hunt["suggested_queries"] = list(suggested_queries)
                hunt["suggested_query_meta"] = list(suggested_query_meta)
                hunt["suggested_query_playbooks"] = list(playbook_ids)
                hunt["suggested_query_hints"] = list(playbook_hints)
                hunts[hunt_index] = hunt
                _write_hunts(data_dir, hunts)

    flash_html = _flash(**flash) if flash else ""
    required_notice_html = (
        "<div class=\"callout callout-warn\">"
        "Completa la busqueda en linea para activar el cliente."
        "</div>"
    )
    if provider_status is None:
        _, provider_status = get_search_provider()
    provider_status = provider_status or ProviderStatus(
        provider="none", label="Disabled", enabled=False
    )
    provider_info = automated_hunter.resolve_provider(os.environ)
    has_key = bool((os.environ.get("SERPAPI_API_KEY") or "").strip())
    evidence_records = _load_evidence(data_dir)
    evidence_counts = _evidence_counts_by_finding(
        [_normalize_evidence(item) for item in evidence_records]
    )
    provider_results_html = _render_provider_results_section(
        client_id=client_id,
        hunt_id=str(hunt_id),
        provider_status=provider_status,
        response=provider_results,
        event_id=provider_event_id,
        message=provider_message,
        default_mode_hidden=default_mode_hidden,
    )

    run_id = ""
    latest_run = hunter_store.load_latest_run_for_client(client_id, data_dir)
    if hunt_report is None:
        if latest_run:
            run_id = str(latest_run.get("run_id") or "")
            if hunt_candidates is None:
                hunt_candidates = _load_candidate_findings(data_dir, run_id)
            hunt_report = _hunt_report_from_run(latest_run, hunt_candidates or [])
    elif hunt_candidates is None and hunt_report:
        run_id = str(hunt_report.get("run_id") or "")
        hunt_candidates = _load_candidate_findings(data_dir, run_id)
    else:
        run_id = str(hunt_report.get("run_id") or "") if hunt_report else ""

    lock_record = None
    if hunt_report and run_id:
        lock_record = _latest_lock(data_dir, "search_run", run_id)
        if lock_record:
            hunt_report = dict(hunt_report)
            hunt_report["locked"] = True
            hunt_report["locked_at"] = lock_record.get("locked_at")
            hunt_report["locked_by"] = lock_record.get("locked_by")
        else:
            hunt_report = dict(hunt_report)
            hunt_report["locked"] = False

    hunt_tasks = []
    if run_id:
        hunt_tasks = _load_review_tasks(data_dir, client_id=client_id, run_id=run_id)

    provider_warning_html = ""
    if provider_status.provider == "serpapi" and not provider_status.enabled:
        provider_warning_html = (
            "<div class=\"callout callout-warn\">"
            "SerpAPI is configured but missing credentials. Manual hunt mode remains available."
            "</div>"
        )

    content = _template_renderer().render(
        "client_hunt.html",
        {
            "flash_html": _mark_safe(flash_html),
            "client_name": client.get("name"),
            "client_id": client_id,
            "approve_icon_html": _mark_safe(_icon_span("approve")),
            "required_notice_html": _mark_safe(required_notice_html),
            "provider_warning_html": _mark_safe(provider_warning_html),
            "hunt_status_html": _render_hunt_status_panel(provider_info, latest_run, has_key),
            "hunt_id": hunt_id,
            "hunt_mode": hunt_mode,
            "prompt_value": prompt_value,
            "targets_value": targets_value,
            "suggested_queries_html": _mark_safe(
                _render_suggested_queries_html(
                    suggested_queries,
                    client_id,
                    str(hunt_id),
                    targets_value,
                    provider_status,
                )
            ),
            "findings_html": _mark_safe(
                _render_findings_html(
                    findings,
                    client_id=client_id,
                    evidence_counts=evidence_counts,
                    return_path=f"/clients/{client_id}/hunt",
                )
            ),
            "provider_results_html": _mark_safe(provider_results_html),
            "hunt_report_html": _render_hunt_report(hunt_report, client_id=client_id),
            "hunt_candidates_html": _render_candidate_table(hunt_candidates, client_id=client_id),
            "hunt_tasks_html": _render_hunt_tasks(hunt_tasks),
            "search_provider_badge_html": _mark_safe(_search_provider_badge(provider_status)),
            "default_mode_selected": "selected" if hunt_mode == "default" else "",
            "manual_mode_selected": "selected" if hunt_mode == "manual" else "",
            "default_mode_hidden": default_mode_hidden,
            "playbooks_line_html": _mark_safe(
                "<div class=\"muted\">Playbooks: "
                + _escape(", ".join(playbook_ids) if playbook_ids else "None")
                + "</div>"
            ),
            "reverse_image_callout_html": _mark_safe(
                (
                    "<div class=\"callout\">Manual step: "
                    + _escape(playbook_hints[0])
                    + " Add matching URLs as findings.</div>"
                )
                if playbook_hints
                else ""
            ),
            "suggested_query_disclaimer_html": _mark_safe(
                "<div class=\"callout callout-warn\">"
                "Queries are suggestions only. Results are advisory only. "
                "Add findings manually and capture/lock evidence explicitly."
                "</div>"
            ),
        },
    )

    body = _render_layout(
        "Busqueda en linea",
        "Busqueda de usos no autorizados antes de activar el cliente.",
        content,
        f"/clients/{client_id}/hunt",
        [
            ("Clientes", "/clients"),
            (client.get("name"), f"/clients/{client_id}"),
            ("Busqueda en linea", None),
        ],
    )
    return ResponseData(body)


def _handle_client_hunt_run(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    mode = _normalize_hunt_mode(_form_value(form, "mode"))
    prompt = _form_value(form, "prompt").strip()
    targets = _parse_identifiers(_form_value(form, "targets"))
    created_by = _form_value(form, "actor").strip() or "Sergio"

    if mode == "manual" and not prompt:
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "Missing prompt", "detail": "Describe what to hunt for."},
        )

    clients = _load_json(_clients_path(data_dir), [])
    if not any(_client_matches(c, client_id) for c in clients):
        return ResponseData("Client not found", status=404)

    works = _load_json(_works_path(data_dir), [])
    client_works = [work for work in works if str(work.get("client_id") or "") == client_id]
    suggested_queries: List[str] = []
    suggested_query_meta: List[Dict[str, Any]] = []
    playbook_ids: List[str] = []
    playbook_hints: List[str] = []
    if mode == "default":
        (
            suggested_queries,
            suggested_query_meta,
            playbook_ids,
            playbook_hints,
        ) = _generate_suggested_queries(
            next((c.get("name") for c in clients if _client_matches(c, client_id)), "") or "",
            client_works,
            targets,
        )

    hunts = _load_hunts(data_dir)
    now = _now_iso()
    hunt_index = _find_active_hunt_index(hunts, client_id)
    if hunt_index is None:
        record = _build_hunt_record(
            client_id=client_id,
            mode=mode,
            prompt=prompt,
            targets=targets,
            suggested_queries=suggested_queries,
            suggested_query_meta=suggested_query_meta,
            suggested_query_playbooks=playbook_ids,
            suggested_query_hints=playbook_hints,
            now=now,
        )
        hunts.append(record)
        hunt_id = record.get("hunt_id")
    else:
        record = hunts[hunt_index]
        record["mode"] = mode
        record["prompt"] = prompt
        record["targets"] = targets
        record["updated_at"] = now
        record.setdefault("findings", [])
        record["suggested_queries"] = list(suggested_queries)
        record["suggested_query_meta"] = list(suggested_query_meta)
        record["suggested_query_playbooks"] = list(playbook_ids)
        record["suggested_query_hints"] = list(playbook_hints)
        hunts[hunt_index] = record
        hunt_id = record.get("hunt_id")

    _write_hunts(data_dir, hunts)
    _append_audit_event(
        data_dir,
        action="hunt.saved",
        client_id=client_id,
        mode=mode,
        counts={
            "targets": len(targets),
            "suggested_queries": len(suggested_queries),
        },
        meta={"hunt_id": hunt_id},
    )

    client_record = next((c for c in clients if _client_matches(c, client_id)), {})
    provider_info = automated_hunter.resolve_provider(os.environ)
    if provider_info.get("provider") == "serpapi" and provider_info.get("enabled"):
        hunt_payload = automated_hunter.run_hunter(
            data_dir=data_dir,
            client_id=client_id,
            created_by=created_by,
        )
        report = hunt_payload.get("report")
        candidates = hunt_payload.get("candidates") or []
        status = str((report or {}).get("status") or "")
        flash = None
        if status.startswith("completed"):
            flash = {
                "tone": "ok",
                "title": "Hunter completed",
                "detail": "Review advisory candidates before any action.",
            }
            if str(client_record.get("status") or "") == "draft":
                engine_client.mark_client_hunt_completed_and_activate(
                    client_id, ctx["data_dir"], ctx["registry_dir"]
                )
        else:
            flash = {
                "tone": "warn",
                "title": "Hunter needs attention",
                "detail": "Review configuration or add works before retrying.",
            }
        return _render_client_hunt(
            client_id,
            flash=flash,
            hunt_report=report,
            hunt_candidates=candidates,
        )
    hunter_store.write_manual_run(
        client_id=client_id,
        created_by=created_by,
        prompt_text=prompt,
        data_dir=data_dir,
    )
    if str(client_record.get("status") or "") == "draft":
        engine_client.mark_client_hunt_completed_and_activate(
            client_id, ctx["data_dir"], ctx["registry_dir"]
        )
        return ResponseData("", status=302, headers=[("Location", "/clients")])

    return ResponseData(
        "",
        status=302,
        headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_saved")],
    )


def _handle_client_hunt_search(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    query = _form_value(form, "query").strip()
    raw_targets = _form_value(form, "targets").strip()
    actor = _form_value(form, "actor").strip() or "Sergio"

    if not query:
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "Missing query", "detail": "Provide a search query."},
            provider_message="Missing query.",
        )

    hunts = _load_hunts(data_dir)
    hunt_index = _find_active_hunt_index(hunts, client_id)
    if hunt_index is None:
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "No active hunt", "detail": "Save the hunt first."},
            provider_message="No active hunt available.",
        )

    hunt = hunts[hunt_index]
    if hunt.get("completed_at"):
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "Hunt completed", "detail": "Start a new hunt."},
            provider_message="Hunt already completed.",
        )

    hunt_id = str(hunt.get("hunt_id") or "")
    targets = _parse_identifiers(raw_targets) if raw_targets else list(hunt.get("targets") or [])

    provider, provider_status = get_search_provider()
    if not provider_status.enabled:
        response = provider.search(query, targets=targets, context={})
        return _render_client_hunt(
            client_id,
            provider_results=response,
            provider_message=response.message,
            provider_status=provider_status,
        )

    limiter = _search_rate_limiter(data_dir)
    actor_key = actor or (request.remote_addr if request else "") or "unknown"
    limit_key = f"{provider_status.provider}:{actor_key}:{client_id}"
    if not limiter.allow(limit_key):
        _append_audit_event(
            data_dir,
            action="hunt.search.rate_limited",
            client_id=client_id,
            mode=str(hunt.get("mode") or "default"),
            meta={
                "hunt_id": hunt_id,
                "provider": provider_status.provider,
                "actor": actor,
            },
        )
        return _render_client_hunt(
            client_id,
            provider_message="Rate limit reached. Please wait before retrying.",
            provider_status=provider_status,
        )

    response = provider.search(query, targets=targets, context={"actor": actor})
    response.results = [result for result in response.results if _is_valid_url(result.url)]

    event_id = str(uuid.uuid4())
    response_summary = _summarize_search_results(response.results)
    event = SearchEvent(
        event_id=event_id,
        org_id=_case_export_org_id(),
        client_id=client_id,
        hunt_id=hunt_id,
        actor=actor,
        provider=response.provider,
        query=response.query,
        targets=targets,
        timestamp=_now_iso(),
        response_summary=response_summary,
        raw_payload_sha256=response.raw_hash,
    )
    append_search_event(
        data_dir,
        event,
        raw_payload=response.raw_payload,
        store_raw_payload=False,
    )
    _append_audit_event(
        data_dir,
        action="hunt.search.performed",
        client_id=client_id,
        mode=str(hunt.get("mode") or "default"),
        meta={
            "hunt_id": hunt_id,
            "provider": response.provider,
            "query": query,
            "event_id": event_id,
        },
        counts={"results": len(response.results)},
    )

    return _render_client_hunt(
        client_id,
        provider_results=response,
        provider_event_id=event_id,
        provider_status=provider_status,
    )


def _handle_client_hunt_add_finding(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    url = _form_value(form, "url").strip()
    note = _form_value(form, "note").strip()
    hunt_id = _form_value(form, "hunt_id").strip()
    search_event_id = _form_value(form, "search_event_id").strip()
    search_rank = _form_value(form, "search_rank").strip()
    provider = _form_value(form, "provider").strip()

    if not url or not _is_valid_url(url):
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_invalid_url")],
        )

    hunts = _load_hunts(data_dir)
    hunt_index = _find_hunt_index_by_id(hunts, hunt_id)
    if hunt_index is None or str(hunts[hunt_index].get("client_id") or "") != client_id:
        hunt_index = _find_active_hunt_index(hunts, client_id)

    if hunt_index is None:
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_missing")],
        )

    hunt = hunts[hunt_index]
    if hunt.get("completed_at"):
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_missing")],
        )

    now = _now_iso()
    findings = hunt.get("findings")
    if not isinstance(findings, list):
        findings = []
    if search_event_id:
        provider_label = provider or "provider"
        rank_label = search_rank or "?"
        audit_note = f"From {provider_label} search event {search_event_id} rank {rank_label}"
        note = f"{note}\n{audit_note}".strip() if note else audit_note
    scope = _resolve_latest_scope_for_client(data_dir, client_id)
    finding_id = str(uuid.uuid4())
    finding_record = {
        "finding_id": finding_id,
        "client_id": client_id,
        "matter_id": scope.get("matter_id") or "",
        "case_id": scope.get("case_id") or "",
        "url": url,
        "note": note,
        "source": provider or "manual",
        "added_at": now,
        "added_by": "Sergio",
        "search_event_id": search_event_id or None,
        "search_rank": search_rank or None,
        "search_provider": provider or None,
    }
    findings.append(dict(finding_record))
    findings_store = _load_findings(data_dir)
    findings_store.append(dict(finding_record))
    _write_findings(data_dir, findings_store)
    hunt["findings"] = findings
    hunt["updated_at"] = now
    hunts[hunt_index] = hunt
    _write_hunts(data_dir, hunts)

    _append_audit_event(
        data_dir,
        action="hunt.finding.add",
        client_id=client_id,
        mode=str(hunt.get("mode") or "default"),
        counts={"findings": len(findings)},
        meta={
            "hunt_id": hunt.get("hunt_id"),
            "finding_id": finding_id,
            "matter_id": scope.get("matter_id") or "",
            "case_id": scope.get("case_id") or "",
            "url": url,
            "search_event_id": search_event_id or None,
            "search_rank": search_rank or None,
            "search_provider": provider or None,
        },
    )

    return ResponseData(
        "",
        status=302,
        headers=[("Location", f"/clients/{client_id}/hunt?flash=finding_added")],
    )


def _handle_client_hunt_complete(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    hunt_id = _form_value(form, "hunt_id").strip()
    completed_by = _form_value(form, "completed_by").strip() or "Sergio"
    activation_reason = _form_value(form, "activation_reason").strip()

    clients = _load_json(_clients_path(data_dir), [])
    if not any(_client_matches(c, client_id) for c in clients):
        return ResponseData("Client not found", status=404)

    hunts = _load_hunts(data_dir)
    hunt_index = _find_hunt_index_by_id(hunts, hunt_id)
    if hunt_index is None or str(hunts[hunt_index].get("client_id") or "") != client_id:
        hunt_index = _find_active_hunt_index(hunts, client_id)

    if hunt_index is None:
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_missing")],
        )

    hunt = hunts[hunt_index]
    if hunt.get("completed_at"):
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_completed")],
        )

    now = _now_iso()
    hunt["completed_at"] = now
    hunt["completed_by"] = completed_by
    hunt["updated_at"] = now
    if activation_reason:
        hunt["activation_reason"] = activation_reason
    hunts[hunt_index] = hunt
    _write_hunts(data_dir, hunts)

    _append_audit_event(
        data_dir,
        action="hunt.completed",
        client_id=client_id,
        mode=str(hunt.get("mode") or "default"),
        meta={
            "hunt_id": hunt.get("hunt_id"),
            "completed_by": completed_by,
            "activation_reason": activation_reason or None,
        },
    )

    engine_client.mark_client_hunt_completed_and_activate(
        client_id, ctx["data_dir"], ctx["registry_dir"]
    )

    return ResponseData(
        "",
        status=302,
        headers=[("Location", f"/clients/{client_id}/hunt?flash=hunt_completed")],
    )


def _handle_client_hunt_promote(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    run_id = _form_value(form, "run_id").strip()
    candidate_id = _form_value(form, "candidate_id").strip()
    url = _form_value(form, "url").strip()
    attorney_note = _form_value(form, "attorney_note").strip()
    created_by = _form_value(form, "actor").strip() or "Sergio"

    clients = _load_json(_clients_path(data_dir), [])
    client = next((c for c in clients if _client_matches(c, client_id)), None)
    if not client:
        return ResponseData("Client not found", status=404)

    allowed, reason = _promotion_gate(client, attorney_note)
    if not allowed:
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "Promotion blocked", "detail": reason},
        )

    if not run_id or not candidate_id:
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "Missing candidate", "detail": "Select a candidate to promote."},
        )

    candidate = None
    candidates = _load_candidate_findings(data_dir, run_id)
    for record in candidates:
        if str(record.get("finding_id") or "") == candidate_id:
            candidate = record
            break
    if not candidate:
        return _render_client_hunt(
            client_id,
            {"tone": "warn", "title": "Candidate not found", "detail": "Unable to locate candidate."},
        )

    risk = automated_hunter.assess_candidate_risk(
        str(candidate.get("url") or url),
        str(candidate.get("title") or ""),
        str(candidate.get("snippet") or ""),
    )
    task_record = {
        "task_id": str(uuid.uuid4()),
        "client_id": client_id,
        "run_id": run_id,
        "candidate_id": candidate_id,
        "url": str(candidate.get("url") or url),
        "flags": risk.get("flags") or [],
        "risk_level": risk.get("risk_level"),
        "attorney_note": attorney_note,
        "status": "review_pending",
        "created_at": _now_iso(),
        "created_by": created_by,
    }
    hunter_store.append_jsonl(_review_tasks_path(data_dir), task_record)
    _append_audit_event(
        data_dir,
        action="hunt.candidate.promoted",
        client_id=client_id,
        mode="automated",
        counts={"review_tasks": 1},
        meta={
            "run_id": run_id,
            "candidate_id": candidate_id,
        },
    )
    return _render_client_hunt(
        client_id,
        {"tone": "ok", "title": "Promotion queued", "detail": "Review task created."},
    )


def _handle_hunt_lock(run_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    client_id = _form_value(form, "client_id").strip()
    locked_by = _form_value(form, "actor").strip() or "Sergio"

    if not run_id:
        return ResponseData("Missing run", status=400)

    existing_lock = _latest_lock(data_dir, "search_run", run_id)
    if existing_lock:
        flash = {
            "tone": "warn",
            "title": "Already locked",
            "detail": "Search run already locked.",
        }
        if client_id:
            return _render_client_hunt(client_id, flash=flash)
        return ResponseData("Already locked", status=409)

    if not _find_run_by_id(data_dir, run_id):
        return ResponseData("Run not found", status=404)

    _append_lock_record(data_dir, "search_run", run_id, locked_by)
    flash = {"tone": "ok", "title": "Run locked", "detail": "Search run marked immutable."}
    if client_id:
        return _render_client_hunt(client_id, flash=flash)
    return ResponseData("Locked", status=200)


def _handle_client_add_work(form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    client_id = _form_value(form, "client_id").strip()
    title = _form_value(form, "title").strip()
    work_type = _form_value(form, "type").strip()
    work_id = _form_value(form, "work_id").strip()
    identifiers_input = _form_value(form, "identifiers")

    if not client_id:
        return ResponseData("Client ID required", status=400)

    clients = _load_json(_clients_path(data_dir), [])
    if not any(_client_matches(c, client_id) for c in clients):
        return ResponseData("Client not found", status=404)

    if not title or not work_type:
        return _render_client_detail(
            client_id,
            {
                "tone": "warn",
                "title": "Missing fields",
                "detail": "Work title and type are required.",
            },
        )

    works = _load_json(_works_path(data_dir), [])

    if work_id:
        if any(str(work.get("work_id") or "") == work_id for work in works):
            work_id = _generate_work_id(works)
    else:
        work_id = _generate_work_id(works)

    identifiers = _parse_identifiers(identifiers_input)

    record = {
        "work_id": work_id,
        "client_id": client_id,
        "title": title,
        "type": work_type,
        "identifiers": identifiers,
    }

    works.append(record)
    _write_json(_works_path(data_dir), works)

    return ResponseData(
        "", status=302, headers=[("Location", f"/clients/{client_id}?flash=work_added")]
    )


def _handle_client_remove(client_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    mode = _form_value(form, "mode").strip().lower()

    clients_path = _clients_path(data_dir)
    clients = _load_json(clients_path, [])
    client_index = next(
        (idx for idx, record in enumerate(clients) if _client_matches(record, client_id)),
        None,
    )
    if client_index is None:
        return ResponseData("Client not found", status=404)

    if mode == "archive":
        archive_matters = _form_value(form, "archive_matters").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        now = _now_iso()
        client = clients[client_index]
        before_state = {"status": client.get("status")}
        client["status"] = "archived"
        client["updated_at"] = now
        client["last_activity"] = now
        clients[client_index] = client
        _write_json(clients_path, clients)

        matters_archived = 0
        if archive_matters:
            matters_path = _matters_path(data_dir)
            matters = _load_json(matters_path, [])
            for matter in matters:
                if str(matter.get("client_id") or "") == client_id:
                    matter["status"] = "archived"
                    matters_archived += 1
            _write_json(matters_path, matters)

        _append_audit_event(
            data_dir,
            action="client.archive",
            client_id=client_id,
            mode="archive",
            before=before_state,
            after={"status": "archived"},
            counts={"matters_archived": matters_archived},
        )
        return ResponseData(
            "", status=302, headers=[("Location", "/clients?flash=client_archived")]
        )

    if mode == "purge":
        confirm_text = _form_value(form, "confirm_text").strip()
        if confirm_text != f"DELETE {client_id}":
            return ResponseData(
                "",
                status=302,
                headers=[("Location", f"/clients/{client_id}?flash=client_purge_denied")],
            )

        before_state = {"status": clients[client_index].get("status")}
        remaining_clients = [
            record for record in clients if not _client_matches(record, client_id)
        ]
        removed_clients = len(clients) - len(remaining_clients)
        _write_json(clients_path, remaining_clients)

        works_path = _works_path(data_dir)
        works = _load_json(works_path, [])
        remaining_works = [
            work for work in works if str(work.get("client_id") or "") != client_id
        ]
        removed_works = len(works) - len(remaining_works)
        _write_json(works_path, remaining_works)

        matters_path = _matters_path(data_dir)
        matters = _load_json(matters_path, [])
        remaining_matters = [
            matter for matter in matters if str(matter.get("client_id") or "") != client_id
        ]
        removed_matters = len(matters) - len(remaining_matters)
        _write_json(matters_path, remaining_matters)

        removed_authorities = 0
        authorities_path = _authorities_path(data_dir)
        if authorities_path.exists():
            authorities = _load_json(authorities_path, [])
            remaining_authorities = [
                authority
                for authority in authorities
                if str(authority.get("client_id") or "") != client_id
            ]
            removed_authorities = len(authorities) - len(remaining_authorities)
            _write_json(authorities_path, remaining_authorities)

        _append_audit_event(
            data_dir,
            action="client.purge",
            client_id=client_id,
            mode="purge",
            before=before_state,
            after={"deleted": True},
            counts={
                "clients_removed": removed_clients,
                "works_removed": removed_works,
                "matters_removed": removed_matters,
                "authorities_removed": removed_authorities,
            },
        )

        return ResponseData(
            "", status=302, headers=[("Location", "/clients?flash=client_purged")]
        )

    return ResponseData("Invalid remove mode", status=400)


def _handle_client_restore(client_id: str) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    clients_path = _clients_path(data_dir)
    clients = _load_json(clients_path, [])
    client_index = next(
        (idx for idx, record in enumerate(clients) if _client_matches(record, client_id)),
        None,
    )
    if client_index is None:
        return ResponseData("Client not found", status=404)

    client = clients[client_index]
    if str(client.get("status") or "") != "archived":
        return ResponseData(
            "", status=302, headers=[("Location", f"/clients/{client_id}")]
        )

    now = _now_iso()
    before_state = {"status": client.get("status")}
    client["status"] = "active"
    client["updated_at"] = now
    client["last_activity"] = now
    clients[client_index] = client
    _write_json(clients_path, clients)

    _append_audit_event(
        data_dir,
        action="client.restore",
        client_id=client_id,
        mode="restore",
        before=before_state,
        after={"status": "active"},
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"/clients/{client_id}?flash=client_restored")]
    )


def _matters_list_href(client_id: str = "", status: str = "", query: str = "") -> str:
    params: Dict[str, str] = {}
    if client_id:
        params["client_id"] = client_id
    if status:
        params["status"] = status
    if query:
        params["q"] = query
    if not params:
        return "/matters"
    return f"/matters?{urlencode(params)}"


def _exports_dir(data_dir: Path) -> Path:
    path = data_dir / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _generate_matter_export(
    data_dir: Path,
    matter: Dict[str, Any],
    client: Optional[Dict[str, Any]],
    works: List[Dict[str, Any]],
) -> Path:
    normalized_matter = _normalize_matter(matter)
    client_payload: Dict[str, Any] = {}
    if client:
        contact = client.get("contact_info") or {}
        client_payload = {
            "client_id": str(client.get("client_id") or client.get("id") or ""),
            "name": client.get("name") or "",
            "status": client.get("status") or "",
            "contact_email": client.get("contact_email") or contact.get("email") or "",
            "jurisdiction": client.get("jurisdiction") or client.get("applicable_law") or "",
        }

    client_id = normalized_matter.get("client_id") or ""
    related_works = [
        {
            "work_id": str(work.get("work_id") or ""),
            "title": work.get("title") or "",
            "type": work.get("type") or "",
            "identifiers": work.get("identifiers") or [],
        }
        for work in works
        if str(work.get("client_id") or "") == client_id
    ]

    evidence_records = _load_evidence(data_dir)
    normalized_evidence = [_normalize_evidence(item) for item in evidence_records]
    case_id = normalized_matter.get("case_id") or ""
    if case_id:
        evidence_items = [
            item
            for item in normalized_evidence
            if item.get("case_id") == case_id
            or item.get("matter_id") == normalized_matter.get("matter_id")
        ]
    else:
        evidence_items = [
            item for item in normalized_evidence if item.get("matter_id") == normalized_matter.get("matter_id")
        ]

    payload = {
        "export_type": "matter_bundle",
        "exported_at": _now_isoz(),
        "disclaimer": automated_hunter.ADVISORY_DISCLAIMER,
        "search_runs": _search_run_summaries(data_dir, str(client_id)),
        "client": client_payload,
        "matter": normalized_matter,
        "works": related_works,
        "evidence": evidence_items,
        "notes": "UI bundle for demo; does not send notices.",
    }

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    filename = f"matter_{normalized_matter.get('matter_id')}_{timestamp}.json"
    export_path = _exports_dir(data_dir) / filename
    _write_json(export_path, payload)
    return export_path


def _generate_case_export(data_dir: Path, case_id: str, org_id: str) -> Path:
    payload = case_export.export_case_packet(case_id=case_id, org_id=org_id)
    if isinstance(payload, dict):
        payload = dict(payload)
        client_id = ""
        client = payload.get("client") or {}
        matter = payload.get("matter") or {}
        client_id = (
            str(client.get("client_id") or client.get("id") or "")
            or str(matter.get("client_id") or "")
        )
        payload["disclaimer"] = automated_hunter.ADVISORY_DISCLAIMER
        payload["search_runs"] = _search_run_summaries(data_dir, client_id) if client_id else []
    export_path = _exports_dir(data_dir) / f"case_{case_id}.json"
    _write_json(export_path, payload)
    return export_path


def _case_db_context(org_id: str) -> Optional[techlaw.RequestContext]:
    try:
        return techlaw.build_context(
            actor_id="sergio-ui",
            actor_type="lawyer",
            actor_display_name="Sergio UI",
            org_id=org_id,
        )
    except Exception:
        return None


def _load_case_status(case_id: str, org_id: str) -> Optional[str]:
    if not case_id or not org_id:
        return None
    ctx = _case_db_context(org_id)
    if not ctx:
        return None
    try:
        with techlaw._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status FROM cases WHERE id = %s AND org_id = %s",
                    (case_id, str(ctx.org_id)),
                )
                row = cur.fetchone()
        return str(row[0]) if row else None
    except Exception:
        return None


def _create_case_shell_for_matter(matter: Dict[str, Any], org_id: str) -> Optional[str]:
    # Matter = operational JSON container; Case = legal DB record (created explicitly).
    ctx = _case_db_context(org_id)
    if not ctx:
        return None
    matter_id = str(matter.get("matter_id") or matter.get("id") or "")
    external_ref = f"matter:{matter_id}"
    title = matter.get("title") or matter.get("description") or "Matter"
    case_id = str(uuid.uuid4())
    try:
        with techlaw._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM cases WHERE org_id = %s AND external_ref = %s",
                    (str(ctx.org_id), external_ref),
                )
                row = cur.fetchone()
                if row:
                    return str(row[0])
                cur.execute(
                    """
                    INSERT INTO cases (id, org_id, title, status, external_ref, created_by)
                    VALUES (%s, %s, %s, 'open', %s, %s)
                    """,
                    (case_id, str(ctx.org_id), title, external_ref, str(ctx.actor_id)),
                )
        return case_id
    except Exception:
        return None


def _render_matters_page(
    client_filter: str = "",
    status_filter: str = "",
    query: str = "",
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    clients = _load_json(_clients_path(data_dir), [])
    matters = _load_matters(data_dir)

    normalized = [_normalize_matter(matter) for matter in matters]
    client_lookup = {
        str(client.get("client_id") or client.get("id") or ""): client for client in clients
    }

    filtered = normalized
    if client_filter:
        filtered = [matter for matter in filtered if matter.get("client_id") == client_filter]
    if status_filter:
        filtered = [matter for matter in filtered if matter.get("status") == status_filter]
    if query:
        needle = query.lower()
        filtered = [
            matter
            for matter in filtered
            if needle in str(matter.get("title") or "").lower()
            or needle in str(matter.get("matter_id") or "").lower()
            or needle in str(
                (client_lookup.get(matter.get("client_id") or "") or {}).get("name") or ""
            ).lower()
        ]

    def _sort_key(item: Dict[str, Any]) -> str:
        return str(item.get("last_activity") or item.get("updated_at") or item.get("opened_at") or "")

    filtered.sort(key=_sort_key, reverse=True)

    rows = []
    for matter in filtered:
        matter_id = _escape(matter.get("matter_id") or "")
        client_id = str(matter.get("client_id") or "")
        client = client_lookup.get(client_id) or {}
        client_name = _escape(client.get("name") or "Cliente desconocido")
        status = str(matter.get("status") or "draft")
        rows.append(
            "<div class=\"table-row\">"
            f"<span><a href=\"/matters/{matter_id}\">{_escape(matter.get('title') or '')}</a></span>"
            f"<span><a href=\"/clients/{_escape(client_id)}\">{client_name}</a></span>"
            f"<span>{_matter_status_badge(status)}</span>"
            f"<span>{_escape(matter.get('opened_at') or '') or '--'}</span>"
            f"<span>{_escape(matter.get('last_activity') or '') or '--'}</span>"
            f"<span><a class=\"btn btn-ghost\" href=\"/matters/{matter_id}\">Open</a></span>"
            "</div>"
        )

    matters_rows = "".join(rows)
    empty_state_html = ""
    if not matters_rows:
        empty_state_html = (
            "<div class=\"callout callout-warn\">"
            "No hay matters disponibles para los filtros actuales."
            "</div>"
        )
        matters_rows = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin matters.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "<span class=\"muted\">--</span>"
            "</div>"
        )

    list_table_html = (
        f"{empty_state_html}"
        "<div class=\"table-scroll\">"
        "<div class=\"table table-6\">"
        "<div class=\"table-row table-header\">"
        "<span>Matter</span>"
        "<span>Cliente</span>"
        "<span>Estado</span>"
        "<span>Inicio</span>"
        "<span>Ultima actividad</span>"
        "<span>Accion</span>"
        "</div>"
        f"<div class=\"table-body\">{matters_rows}</div>"
        "</div>"
        "</div>"
    )

    status_order = ["", "draft", "in_review", "open", "closed", "archived"]
    status_options = []
    for status in status_order:
        label = "Todos los estados" if not status else _matter_status_label(status)
        selected = " selected" if status == status_filter else ""
        status_options.append(
            f"<option value=\"{_escape(status)}\"{selected}>{_escape(label)}</option>"
        )

    client_hint_html = ""
    if client_filter:
        client = client_lookup.get(client_filter) or {}
        client_label = client.get("name") or client_filter
        clear_href = _matters_list_href(status=status_filter, query=query)
        client_hint_html = (
            "<div class=\"callout\">"
            f"Filtrado por cliente: <strong>{_escape(client_label)}</strong> · "
            f"<a href=\"{_escape(clear_href)}\">Limpiar filtro</a>"
            "</div>"
        )

    hidden_client_input = ""
    if client_filter:
        hidden_client_input = (
            f"<input type=\"hidden\" name=\"client_id\" value=\"{_escape(client_filter)}\">"
        )

    content = _template_renderer().render(
        "matters.html",
        {
            "list_table_html": _mark_safe(list_table_html),
            "page_hint_html": _mark_safe(client_hint_html),
            "new_matter_href": f"/matters/new?client_id={client_filter}" if client_filter else "/matters/new",
            "status_options_html": _mark_safe("".join(status_options)),
            "query_value": query,
            "client_filter_input_html": _mark_safe(hidden_client_input),
        },
    )

    body = _render_layout(
        "Matters",
        "Registro operativo de matters y estatus.",
        content,
        "/matters",
        [("Matters", None)],
    )
    return ResponseData(body)


def _render_matter_new(
    flash: Optional[Dict[str, str]] = None,
    form_values: Optional[Dict[str, str]] = None,
    selected_client_id: str = "",
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    clients = _load_json(_clients_path(data_dir), [])
    values = form_values or {}
    chosen_client_id = values.get("client_id") or selected_client_id

    client_picker_html = ""
    client_notice_html = ""
    client = None
    if chosen_client_id:
        client = next((c for c in clients if _client_matches(c, chosen_client_id)), None)
    if client:
        cid = _escape(str(client.get("client_id") or client.get("id") or ""))
        client_picker_html = (
            f"<input type=\"hidden\" name=\"client_id\" value=\"{cid}\">"
            "<div class=\"field\">"
            "<label>Cliente</label>"
            f"<div class=\"muted\">{_escape(client.get('name') or '')} · {cid}</div>"
            "</div>"
        )
    else:
        if not clients:
            client_notice_html = (
                "<div class=\"callout callout-warn\">"
                "Primero registra un cliente para crear matters."
                "</div>"
            )
        options = ["<option value=\"\">Selecciona cliente</option>"]
        for item in clients:
            cid = str(item.get("client_id") or item.get("id") or "")
            selected = " selected" if cid == chosen_client_id else ""
            options.append(f"<option value=\"{_escape(cid)}\"{selected}>{_escape(item.get('name') or '')}</option>")
        client_picker_html = (
            "<div class=\"field\">"
            "<label for=\"client_id\">Cliente</label>"
            "<select id=\"client_id\" name=\"client_id\" required>"
            f"{''.join(options)}"
            "</select>"
            "</div>"
        )

    status_order = ["draft", "in_review", "open", "closed", "archived"]
    status_value = values.get("status") or "draft"
    status_options = []
    for status in status_order:
        selected = " selected" if status == status_value else ""
        status_options.append(
            f"<option value=\"{_escape(status)}\"{selected}>{_escape(_matter_status_label(status))}</option>"
        )

    flash_html = _flash(**flash) if flash else ""
    content = _template_renderer().render(
        "matter_new.html",
        {
            "flash_html": _mark_safe(flash_html),
            "client_picker_html": _mark_safe(client_picker_html),
            "client_notice_html": _mark_safe(client_notice_html),
            "title_value": values.get("title", ""),
            "status_options_html": _mark_safe("".join(status_options)),
            "notes_value": values.get("notes", ""),
            "cancel_href": "/matters",
        },
    )

    body = _render_layout(
        "Nuevo matter",
        "Registro inicial del matter con enfoque audit-first.",
        content,
        "/matters/new",
        [("Matters", "/matters"), ("Nuevo", None)],
    )
    return ResponseData(body)


def _handle_matter_create(form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    client_id = _form_value(form, "client_id").strip()
    title = _form_value(form, "title").strip()
    status = _form_value(form, "status").strip() or "draft"
    notes = _form_value(form, "notes").strip()

    if status not in _MATTER_STATUSES:
        status = "draft"

    clients = _load_json(_clients_path(data_dir), [])
    if not client_id or not any(_client_matches(client, client_id) for client in clients):
        return _render_matter_new(
            {"tone": "warn", "title": "Cliente requerido", "detail": "Selecciona un cliente valido."},
            {"title": title, "status": status, "notes": notes, "client_id": client_id},
        )

    if not title:
        return _render_matter_new(
            {"tone": "warn", "title": "Titulo requerido", "detail": "Ingresa un titulo para el matter."},
            {"title": title, "status": status, "notes": notes, "client_id": client_id},
        )

    matters = _load_matters(data_dir)
    matter_id = str(uuid.uuid4())
    now = _now_isoz()
    record: Dict[str, Any] = {
        "matter_id": matter_id,
        "client_id": client_id,
        "title": title,
        "description": title,
        "status": status,
        "opened_at": now,
        "updated_at": now,
        "last_activity": now,
    }
    if notes:
        record["notes"] = notes

    matters.append(record)
    _write_matters(data_dir, matters)

    _append_audit_event(
        data_dir,
        action="matter.create",
        client_id=client_id,
        mode="matter",
        after={"matter_id": matter_id, "title": title, "status": status},
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"/matters/{matter_id}?flash=matter_created")]
    )


def _render_matter_detail(
    matter_id: str,
    flash: Optional[Dict[str, str]] = None,
    export_path: str = "",
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    matters = _load_matters(data_dir)
    matter_index = _find_matter_index(matters, matter_id)
    if matter_index is None:
        return ResponseData("Matter not found", status=404)

    matter = matters[matter_index]
    normalized = _normalize_matter(matter)
    client_id = normalized.get("client_id") or ""
    clients = _load_json(_clients_path(data_dir), [])
    client = next((c for c in clients if _client_matches(c, client_id)), None)
    client_name = client.get("name") if client else "Cliente desconocido"

    status = str(normalized.get("status") or "draft")
    status_badge = _matter_status_badge(status)

    case_id = str(matter.get("case_id") or "")
    state, _clients_raw, _works_raw = _load_ui_state()
    case_record = next((c for c in state.get("cases", []) if c.get("case_id") == case_id), None)
    case_summary_html = ""
    case_actions_html = ""
    decision_gates_section_html = ""
    if case_id:
        org_id = _case_export_org_id()
        case_status = _load_case_status(case_id, org_id) or "unknown"
        case_summary_html = (
            "<div class=\"panel-grid\">"
            "<div class=\"mini-panel\">"
            "<div class=\"eyebrow\">Case ID</div>"
            f"<div>{_escape(case_id)}</div>"
            "</div>"
            "<div class=\"mini-panel\">"
            "<div class=\"eyebrow\">Estado</div>"
            f"<div>{_case_status_badge(case_status)}</div>"
            "</div>"
            "</div>"
        )
        export_filename = f"case_{case_id}.json"
        export_path = _exports_dir(data_dir) / export_filename
        export_download_html = ""
        if export_path.exists():
            export_download_html = _button_link_icon(
                "Download export", f"/exports/{_escape(export_filename)}", "export", "ghost"
            )
        case_actions_html = (
            f"<form method=\"post\" action=\"/cases/{_escape(case_id)}/export\">"
            "<button class=\"btn btn-secondary\" type=\"submit\">"
            f"{_icon_span('export')}Generate export</button>"
            "</form>"
            f"{export_download_html}"
        )
        decision_gates_section_html = (
            "<section class=\"panel\">"
            "<div class=\"section-header\">"
            "<h3>Decision Gates</h3>"
            "<p class=\"muted\">Read-only status checks for §512 compliance. No actions are triggered.</p>"
            "</div>"
            f"{_build_decision_gates_html(case_id, case_record, state)}"
            "</section>"
        )
    else:
        case_summary_html = (
            "<div class=\"callout\">No legal case created yet.</div>"
        )
        case_actions_html = (
            f"<form method=\"post\" action=\"/matters/{_escape(matter_id)}/create-case\">"
            "<button class=\"btn btn-secondary\" type=\"submit\">Create Legal Case</button>"
            "</form>"
        )

    evidence_records = _load_evidence(data_dir)
    normalized_evidence = [_normalize_evidence(item) for item in evidence_records]
    evidence_items = [
        item
        for item in normalized_evidence
        if str(item.get("matter_id") or "") == matter_id
        or (case_id and str(item.get("case_id") or "") == case_id)
    ]
    evidence_rows = []
    for item in evidence_items:
        evidence_id = _escape(item.get("evidence_id") or "")
        state_value = str(item.get("state") or "unlocked")
        is_locked = state_value.lower() == "locked"
        state_badge = _evidence_state_badge(state_value)
        lock_action = ""
        if not is_locked:
            lock_action = (
                f"<form method=\"post\" action=\"/evidence/{evidence_id}/lock\">"
                f"<input type=\"hidden\" name=\"redirect\" value=\"/matters/{_escape(matter_id)}\">"
                "<button class=\"btn btn-ghost\" type=\"submit\">"
                f"{_icon_span('lock')}Lock evidence</button>"
                "</form>"
            )
        source_display = (
            _escape(item.get("source_url") or "")
            or _escape(item.get("archive_url") or "")
            or _escape(item.get("file_path") or "")
        )
        row_class = "table-row is-locked" if is_locked else "table-row"
        evidence_rows.append(
            f"<div class=\"{row_class}\">"
            f"<span>{_escape(item.get('capture_type') or '')}</span>"
            f"<span>{source_display}</span>"
            f"<span>{_escape(item.get('captured_at') or '')}</span>"
            f"<span>{state_badge}</span>"
            f"<span>{lock_action}</span>"
            "</div>"
        )
    evidence_rows_html = "".join(evidence_rows)
    evidence_empty_html = ""
    if not evidence_rows_html:
        evidence_empty_html = (
            "<div class=\"callout callout-warn\">"
            "No hay evidencia registrada aun."
            "</div>"
        )
        evidence_rows_html = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin evidencia.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    evidence_form_html = (
        f"<form class=\"panel-form\" method=\"post\" action=\"/matters/{_escape(matter_id)}/evidence/add\">"
        "<label for=\"evidence_source\">URL o descripcion</label>"
        "<input id=\"evidence_source\" name=\"source\" type=\"text\" placeholder=\"https://... o descripcion\" required>"
        "<label for=\"evidence_type\">Tipo</label>"
        "<select id=\"evidence_type\" name=\"evidence_type\" required>"
        "<option value=\"\">Selecciona tipo</option>"
        "<option value=\"url\">url</option>"
        "<option value=\"screenshot\">screenshot</option>"
        "<option value=\"document\">document</option>"
        "</select>"
        "<label for=\"evidence_notes\">Notas</label>"
        "<textarea id=\"evidence_notes\" name=\"notes\" rows=\"3\" placeholder=\"Notas opcionales\"></textarea>"
        "<div class=\"muted\">Evidence is immutable once locked.</div>"
        "<button class=\"btn btn-primary\" type=\"submit\">Add Evidence (manual)</button>"
        "</form>"
    )

    findings_records = _load_findings(data_dir)
    findings_for_matter = _filter_findings_for_scope(
        findings_records,
        client_id=client_id,
        matter_id=matter_id,
        case_id=case_id,
    )
    findings_for_matter.sort(key=lambda item: str(item.get("added_at") or ""), reverse=True)
    findings_html = _render_findings_html(
        findings_for_matter,
        client_id=client_id,
        evidence_counts=_evidence_counts_by_finding(normalized_evidence),
        return_path=f"/matters/{matter_id}",
    )

    works = _load_json(_works_path(data_dir), [])
    checklists = _load_checklists(data_dir)
    checklist_record = _latest_checklist(checklists, "matter", matter_id)
    readiness = _build_readiness(
        scope="matter",
        scope_id=matter_id,
        client_id=client_id,
        matter_exists=True,
        matter_id=matter_id,
        case_id=case_id,
        works=works,
        findings=findings_records,
        evidence=normalized_evidence,
        checklist=checklist_record,
    )
    missing_items = readiness.get("missing") or []
    if missing_items:
        missing_html = "<ul>" + "".join(f"<li>{_escape(item)}</li>" for item in missing_items) + "</ul>"
    else:
        missing_html = "<div class=\"muted\">No missing requirements.</div>"
    readiness_panel_html = (
        "<section class=\"panel\">"
        "<div class=\"section-header\">"
        "<h3>Readiness</h3>"
        "<p class=\"muted\">Ready for Draft Notice requires locked evidence + good-faith checklist.</p>"
        "</div>"
        "<div class=\"panel-grid\">"
        "<div class=\"mini-panel\">"
        "<div class=\"eyebrow\">Ready for Draft Notice</div>"
        f"<div>{'YES' if readiness.get('ready') else 'NO'}</div>"
        "</div>"
        "<div class=\"mini-panel\">"
        "<div class=\"eyebrow\">Missing requirements</div>"
        f"{missing_html}"
        "</div>"
        "</div>"
        "<div class=\"section-header\">"
        "<h4>Good-faith checklist</h4>"
        "</div>"
        f"{_render_good_faith_checklist('matter', matter_id, client_id, checklist_record)}"
        "</section>"
    )

    export_callout_html = ""
    if export_path:
        filename = Path(export_path).name
        download_href = f"/exports/{_escape(filename)}"
        export_callout_html = (
            "<div class=\"callout\">"
            "<div><strong>Export listo.</strong></div>"
            f"<div class=\"muted\">{_escape(export_path)}</div>"
            "<div class=\"action-row\">"
            f"<a class=\"btn btn-ghost\" href=\"{download_href}\">Descargar</a>"
            f"<button class=\"btn btn-ghost\" type=\"button\" data-copy=\"{_escape(export_path)}\">Copiar ruta</button>"
            "</div>"
            "</div>"
        )

    status_order = ["draft", "in_review", "open", "closed", "archived"]
    status_options = []
    for value in status_order:
        selected = " selected" if value == status else ""
        status_options.append(
            f"<option value=\"{_escape(value)}\"{selected}>{_escape(_matter_status_label(value))}</option>"
        )

    flash_html = _flash(**flash) if flash else ""
    content = _template_renderer().render(
        "matter_detail.html",
        {
            "flash_html": _mark_safe(flash_html),
            "export_callout_html": _mark_safe(export_callout_html),
            "matter_id": normalized.get("matter_id"),
            "title": normalized.get("title"),
            "status": status,
            "status_badge_html": _mark_safe(status_badge),
            "client_name": client_name,
            "client_id": client_id,
            "opened_at": normalized.get("opened_at") or "--",
            "updated_at": normalized.get("updated_at") or "--",
            "last_activity": normalized.get("last_activity") or "--",
            "notes_value": matter.get("notes") or "",
            "status_options_html": _mark_safe("".join(status_options)),
            "export_icon_html": _mark_safe(_icon_span("export")),
            "case_summary_html": _mark_safe(case_summary_html),
            "case_actions_html": _mark_safe(case_actions_html),
            "decision_gates_section_html": _mark_safe(decision_gates_section_html),
            "readiness_panel_html": _mark_safe(readiness_panel_html),
            "findings_html": _mark_safe(findings_html),
            "evidence_rows_html": _mark_safe(evidence_rows_html),
            "evidence_empty_html": _mark_safe(evidence_empty_html),
            "evidence_form_html": _mark_safe(evidence_form_html),
        },
    )

    body = _render_layout(
        "Matter",
        "Detalle y acciones del matter.",
        content,
        f"/matters/{matter_id}",
        [("Matters", "/matters"), (normalized.get("title") or "Matter", None)],
    )
    return ResponseData(body)


def _handle_matter_update(matter_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    matters = _load_matters(data_dir)
    matter_index = _find_matter_index(matters, matter_id)
    if matter_index is None:
        return ResponseData("Matter not found", status=404)

    record = matters[matter_index]
    before = {
        "title": record.get("title") or record.get("description") or "",
        "status": record.get("status") or "draft",
        "notes": record.get("notes") or "",
    }

    title = _form_value(form, "title").strip()
    status = _form_value(form, "status").strip() or before["status"]
    notes = _form_value(form, "notes").strip()

    if not title:
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"/matters/{matter_id}?flash=matter_invalid")],
        )

    if status not in _MATTER_STATUSES:
        status = before["status"]

    now = _now_isoz()
    record["title"] = title
    record["description"] = record.get("description") or title
    record["status"] = status
    record["notes"] = notes
    record["updated_at"] = now
    record["last_activity"] = now

    matters[matter_index] = record
    _write_matters(data_dir, matters)

    _append_audit_event(
        data_dir,
        action="matter.update",
        client_id=str(record.get("client_id") or ""),
        mode="matter",
        before=before,
        after={"title": title, "status": status, "notes": notes},
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"/matters/{matter_id}?flash=matter_updated")]
    )


def _handle_matter_export(matter_id: str) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    matters = _load_matters(data_dir)
    matter_index = _find_matter_index(matters, matter_id)
    if matter_index is None:
        return ResponseData("Matter not found", status=404)

    matter = matters[matter_index]
    clients = _load_json(_clients_path(data_dir), [])
    works = _load_json(_works_path(data_dir), [])
    client = next(
        (c for c in clients if _client_matches(c, str(matter.get("client_id") or ""))),
        None,
    )

    export_path = _generate_matter_export(data_dir, matter, client, works)

    now = _now_isoz()
    matter["updated_at"] = now
    matter["last_activity"] = now
    matters[matter_index] = matter
    _write_matters(data_dir, matters)

    _append_audit_event(
        data_dir,
        action="matter.export",
        client_id=str(matter.get("client_id") or ""),
        mode="matter",
        meta={
            "matter_id": str(matter.get("matter_id") or matter.get("id") or ""),
            "export_path": str(export_path),
        },
    )

    query = urlencode({"flash": "matter_exported", "export_path": str(export_path)})
    return ResponseData("", status=302, headers=[("Location", f"/matters/{matter_id}?{query}")])


def _handle_matter_create_case(matter_id: str) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    matters = _load_matters(data_dir)
    matter_index = _find_matter_index(matters, matter_id)
    if matter_index is None:
        return ResponseData("Matter not found", status=404)

    record = matters[matter_index]
    if record.get("case_id"):
        return ResponseData(
            "", status=302, headers=[("Location", f"/matters/{matter_id}")]
        )

    org_id = _case_export_org_id()
    case_id = _create_case_shell_for_matter(record, org_id)
    if not case_id:
        return ResponseData(
            "", status=302, headers=[("Location", f"/matters/{matter_id}?flash=matter_case_failed")]
        )

    now = _now_isoz()
    record["case_id"] = case_id
    record["updated_at"] = now
    record["last_activity"] = now
    matters[matter_index] = record
    _write_matters(data_dir, matters)

    _append_audit_event(
        data_dir,
        action="matter.create_case",
        client_id=str(record.get("client_id") or ""),
        mode="matter",
        meta={"matter_id": matter_id, "case_id": case_id},
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"/matters/{matter_id}?flash=matter_case_created")]
    )


def _safe_filename(value: str) -> str:
    name = os.path.basename(value or "")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or "evidence"


def _evidence_files_dir(data_dir: Path) -> Path:
    root = _rights_dir(data_dir) / "evidence_files"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _save_uploaded_evidence(file_storage: Any, data_dir: Path, evidence_id: str) -> Dict[str, Any]:
    filename = _safe_filename(getattr(file_storage, "filename", "") or "")
    target_dir = _evidence_files_dir(data_dir) / evidence_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / filename
    hasher = hashlib.sha256()
    size_bytes = 0
    with target_path.open("wb") as handle:
        while True:
            chunk = file_storage.stream.read(8192)
            if not chunk:
                break
            handle.write(chunk)
            hasher.update(chunk)
            size_bytes += len(chunk)
    return {
        "file_path": str(target_path),
        "sha256": hasher.hexdigest(),
        "size_bytes": size_bytes,
        "mime_type": getattr(file_storage, "mimetype", "") or "",
    }


def _safe_redirect_path(value: str, default: str = "/") -> str:
    if value and value.startswith("/") and not value.startswith("//"):
        return value
    return default


def _get_finding_by_id(findings: List[Dict[str, Any]], finding_id: str) -> Optional[Dict[str, Any]]:
    for item in findings:
        if str(item.get("finding_id") or "") == finding_id:
            return item
    return None


def _render_evidence_capture(
    client_id: str,
    finding_id: str,
    *,
    flash: Optional[Dict[str, str]] = None,
    return_path: str = "",
    matter_id: str = "",
    case_id: str = "",
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    findings = _load_findings(data_dir)
    finding = _get_finding_by_id(findings, finding_id)
    if not finding:
        return ResponseData("Finding not found", status=404)
    flash_html = _flash(**flash) if flash else ""
    capture_options = [
        ("screenshot", "screenshot"),
        ("pdf", "pdf"),
        ("archive", "archive"),
        ("other", "other"),
    ]
    options_html = []
    for value, label in capture_options:
        options_html.append(f"<option value=\"{_escape(value)}\">{_escape(label)}</option>")
    content = _template_renderer().render(
        "evidence_capture.html",
        {
            "flash_html": _mark_safe(flash_html),
            "client_id": client_id,
            "finding_id": finding_id,
            "finding_url": finding.get("url") or "",
            "capture_type_options_html": _mark_safe("".join(options_html)),
            "return_path": return_path,
            "matter_id": matter_id,
            "case_id": case_id,
        },
    )
    body = _render_layout(
        "Capture Evidence",
        "Manual-only evidence capture. Evidence is immutable once locked.",
        content,
        f"/clients/{client_id}/hunt/finding/{finding_id}/evidence/new",
        [("Clientes", "/clients"), ("Capture Evidence", None)],
    )
    return ResponseData(body)


def _handle_evidence_capture_submit(
    client_id: str,
    finding_id: str,
    *,
    form: Any,
    files: Any,
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    findings = _load_findings(data_dir)
    finding = _get_finding_by_id(findings, finding_id)
    if not finding:
        return ResponseData("Finding not found", status=404)

    capture_type = _form_value(form, "capture_type").strip()
    capture_note = _form_value(form, "capture_note").strip()
    archive_url = _form_value(form, "archive_url").strip()
    sha256 = _form_value(form, "sha256").strip()
    size_bytes_raw = _form_value(form, "size_bytes").strip()
    mime_type = _form_value(form, "mime_type").strip()
    return_path = _safe_redirect_path(_form_value(form, "return_path").strip(), f"/clients/{client_id}/hunt")

    if not capture_type or not capture_note:
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"{return_path}?flash=evidence_invalid")],
        )

    file_storage = files.get("evidence_file") if files else None
    has_upload = bool(file_storage and getattr(file_storage, "filename", ""))
    has_hash = bool(sha256 and size_bytes_raw and mime_type)
    has_archive = bool(archive_url)
    if not (has_upload or has_hash or has_archive):
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"{return_path}?flash=evidence_invalid")],
        )

    size_bytes = ""
    if size_bytes_raw:
        try:
            size_bytes = int(size_bytes_raw)
        except ValueError:
            size_bytes = ""

    evidence_id = str(uuid.uuid4())
    file_payload: Dict[str, Any] = {}
    if has_upload:
        file_payload = _save_uploaded_evidence(file_storage, data_dir, evidence_id)
        sha256 = file_payload.get("sha256", "")
        size_bytes = file_payload.get("size_bytes", "")
        mime_type = file_payload.get("mime_type", "")

    now = _now_isoz()
    record = {
        "evidence_id": evidence_id,
        "client_id": str(finding.get("client_id") or client_id),
        "matter_id": str(finding.get("matter_id") or _form_value(form, "matter_id").strip() or ""),
        "case_id": str(finding.get("case_id") or _form_value(form, "case_id").strip() or ""),
        "finding_id": finding_id,
        "capture_type": capture_type,
        "source_url": str(finding.get("url") or ""),
        "archive_url": archive_url,
        "file_path": file_payload.get("file_path", ""),
        "sha256": sha256,
        "size_bytes": size_bytes,
        "mime_type": mime_type,
        "capture_note": capture_note,
        "captured_at": now,
        "captured_by": "Sergio",
        "state": "unlocked",
    }

    evidence = _load_evidence(data_dir)
    evidence.append(record)
    _write_evidence(data_dir, evidence)

    _append_audit_event(
        data_dir,
        action="evidence.capture",
        client_id=str(record.get("client_id") or ""),
        mode="evidence",
        meta={
            "evidence_id": evidence_id,
            "finding_id": finding_id,
            "matter_id": record.get("matter_id") or "",
            "case_id": record.get("case_id") or "",
            "capture_type": capture_type,
        },
    )

    return ResponseData(
        "",
        status=302,
        headers=[("Location", f"{return_path}?flash=evidence_added")],
    )


def _handle_checklist_complete(scope: str, scope_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    scope = (scope or "").strip().lower()
    if scope not in {"matter", "case"}:
        return ResponseData("Invalid scope", status=400)

    redirect_path = f"/matters/{scope_id}" if scope == "matter" else f"/cases/{scope_id}"
    client_id = _form_value(form, "client_id").strip()
    completed_by = _form_value(form, "completed_by").strip() or "Sergio"

    checklists = _load_checklists(data_dir)
    latest = _latest_checklist(checklists, scope, scope_id)
    if _checklist_is_complete(latest):
        return ResponseData(
            "", status=302, headers=[("Location", f"{redirect_path}?flash=checklist_saved")]
        )

    attestations: List[Dict[str, Any]] = []
    missing = False
    for item in _GOOD_FAITH_ATTESTATIONS:
        key = item["key"]
        checked = bool(_form_value(form, f"attest_{key}"))
        if not checked:
            missing = True
        attestations.append({"key": key, "text": item["text"], "checked": checked})

    if missing:
        return ResponseData(
            "", status=302, headers=[("Location", f"{redirect_path}?flash=checklist_incomplete")]
        )

    record = {
        "checklist_id": str(uuid.uuid4()),
        "scope": scope,
        "scope_id": scope_id,
        "client_id": client_id,
        "version": _CHECKLIST_VERSION,
        "attestations": attestations,
        "completed_at": _now_isoz(),
        "completed_by": completed_by,
        "created_at": _now_isoz(),
    }
    checklists.append(record)
    _write_checklists(data_dir, checklists)

    _append_audit_event(
        data_dir,
        action="checklist.completed",
        client_id=client_id,
        mode="checklist",
        meta={
            "scope": scope,
            "scope_id": scope_id,
            "checklist_id": record["checklist_id"],
            "version": record["version"],
        },
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"{redirect_path}?flash=checklist_saved")]
    )


def _handle_evidence_add(
    *,
    matter_id: str = "",
    case_id: str = "",
    form: Any,
    redirect_path: str,
) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    source = _form_value(form, "source").strip()
    capture_type = _form_value(form, "evidence_type").strip()
    notes = _form_value(form, "notes").strip()

    if not source or not capture_type:
        return ResponseData(
            "",
            status=302,
            headers=[("Location", f"{redirect_path}?flash=evidence_invalid")],
        )

    evidence = _load_evidence(data_dir)
    now = _now_isoz()
    client_id = ""
    if matter_id:
        matters = _load_matters(data_dir)
        matter_index = _find_matter_index(matters, matter_id)
        if matter_index is not None:
            matter_record = matters[matter_index]
            client_id = str(matter_record.get("client_id") or "")
            if not case_id:
                case_id = str(matter_record.get("case_id") or "")
    if not client_id and case_id:
        state, _clients_raw, _works_raw = _load_ui_state()
        case = next((c for c in state.get("cases", []) if c.get("case_id") == case_id), None)
        if case:
            client_id = str(case.get("client_id") or "")
    record = {
        "evidence_id": str(uuid.uuid4()),
        "client_id": client_id,
        "matter_id": matter_id,
        "case_id": case_id,
        "capture_type": capture_type,
        "source_url": source,
        "capture_note": notes,
        "captured_at": now,
        "captured_by": "Sergio",
        "sha256": "pending",
        "state": "unlocked",
    }
    evidence.append(record)
    _write_evidence(data_dir, evidence)

    _append_audit_event(
        data_dir,
        action="evidence.add",
        client_id=client_id,
        mode="evidence",
        meta={
            "evidence_id": record["evidence_id"],
            "matter_id": matter_id,
            "case_id": case_id,
        },
    )

    return ResponseData(
        "",
        status=302,
        headers=[("Location", f"{redirect_path}?flash=evidence_added")],
    )


def _handle_evidence_lock(evidence_id: str, form: Any) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    redirect_path = _form_value(form, "redirect").strip() or "/"
    evidence = _load_evidence(data_dir)
    index = next(
        (
            idx
            for idx, record in enumerate(evidence)
            if str(record.get("evidence_id") or record.get("id") or "") == evidence_id
        ),
        None,
    )
    if index is None:
        return ResponseData("Evidence not found", status=404)

    record = evidence[index]
    if str(record.get("state") or "") == "locked":
        return ResponseData(
            "", status=302, headers=[("Location", f"{redirect_path}?flash=evidence_locked")]
        )

    now = _now_isoz()
    record["state"] = "locked"
    record["locked_at"] = now
    record["locked_by"] = "Sergio"
    evidence[index] = record
    _write_evidence(data_dir, evidence)

    _append_audit_event(
        data_dir,
        action="evidence.lock",
        client_id="",
        mode="evidence",
        meta={
            "evidence_id": evidence_id,
            "matter_id": str(record.get("matter_id") or ""),
            "case_id": str(record.get("case_id") or ""),
        },
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"{redirect_path}?flash=evidence_locked")]
    )


def _render_export_download(filename: str) -> ResponseData:
    if not filename or Path(filename).name != filename:
        return ResponseData("Invalid filename", status=400)
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    export_dir = _exports_dir(data_dir).resolve()
    export_path = (export_dir / filename).resolve()
    # Security check: resolved path must stay within the exports directory.
    if export_path.parent != export_dir:
        return ResponseData("Invalid filename", status=400)
    if not export_path.exists():
        return ResponseData("Export not found", status=404)
    content = export_path.read_text(encoding="utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Disposition", f"attachment; filename=\"{filename}\""),
    ]
    return ResponseData(content, headers=headers)


def _render_cases_page(client_filter: str = "", status_filter: str = "") -> ResponseData:
    state, _clients_raw, _works_raw = _load_ui_state()
    clients = state["clients"]
    cases = state["cases"]

    def _status_label(value: str) -> str:
        mapping = {
            "draft": "Borrador",
            "in_review": "En revision",
            "pending": "Pendiente",
            "approved": "Aprobado",
            "sent": "Enviado",
            "actioned": "Finalizado",
        }
        return mapping.get(value, value.title())

    filtered = cases
    if client_filter:
        filtered = [c for c in filtered if c.get("client_id") == client_filter]
    if status_filter:
        filtered = [c for c in filtered if c.get("status") == status_filter]

    rows = []
    for case in filtered:
        case_id = _escape(case.get("case_id") or "")
        status = _status_label(str(case.get("status") or ""))
        rows.append(
            "<div class=\"table-row\">"
            f"<span><a href=\"/cases/{case_id}\">{_escape(case.get('title') or '')}</a></span>"
            f"<span>{_escape(case.get('client_name') or '')}</span>"
            f"<span>{_status_badge(status, 'ok' if status in {'Aprobado', 'Enviado'} else 'warn')}</span>"
            f"<span>{_escape(case.get('next_deadline') or '')}</span>"
            f"<span>{_escape(case.get('last_activity') or '')}</span>"
            f"<span><a class=\"btn btn-ghost\" href=\"/cases/{case_id}\">Ver detalle</a></span>"
            "</div>"
        )

    cases_rows = "".join(rows)
    empty_state_html = ""
    if not cases_rows:
        empty_state_html = (
            "<div class=\"callout callout-warn\">"
            "No hay casos disponibles para los filtros actuales."
            "</div>"
        )
        cases_rows = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin casos.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "<span class=\"muted\">--</span>"
            "</div>"
        )

    client_options = ["<option value=\"\">Todos los clientes</option>"]
    for client in clients:
        cid = _escape(client.get("client_id") or "")
        selected = " selected" if cid == client_filter else ""
        client_options.append(
            f"<option value=\"{cid}\"{selected}>{_escape(client.get('name') or '')}</option>"
        )

    status_values = ["draft", "in_review", "approved", "sent"]
    status_options = ["<option value=\"\">Todos los estados</option>"]
    for status in status_values:
        selected = " selected" if status == status_filter else ""
        status_options.append(
            f"<option value=\"{status}\"{selected}>{_escape(_status_label(status))}</option>"
        )

    content = _template_renderer().render(
        "cases.html",
        {
            "cases_rows_html": _mark_safe(cases_rows),
            "empty_state_html": _mark_safe(empty_state_html),
            "client_options_html": _mark_safe("".join(client_options)),
            "status_options_html": _mark_safe("".join(status_options)),
        },
    )

    body = _render_layout(
        "Casos",
        "Estado general de casos y plazos.",
        content,
        "/cases",
        [("Casos", None)],
    )
    return ResponseData(body)


def _render_case_detail(case_id: str, flash: Optional[Dict[str, str]] = None) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    state, _clients_raw, _works_raw = _load_ui_state()
    case = next((c for c in state["cases"] if c.get("case_id") == case_id), None)
    if not case:
        return ResponseData("Case not found", status=404)

    status = str(case.get("status") or "draft")
    status_label = status.replace("_", " ").title()
    status_badge = _status_badge(
        status_label,
        "ok" if status in {"approved", "sent"} else "warn",
    )
    approval_banner = ""
    if case.get("approval_state") == "pending":
        approval_banner = (
            "<div class=\"banner warn\">"
            "Requiere aprobacion legal antes del envio."
            "</div>"
        )

    export_filename = f"case_{case_id}.json"
    export_path = _exports_dir(data_dir) / export_filename
    export_download_html = ""
    if export_path.exists():
        export_download_html = _button_link_icon(
            "Download export", f"/exports/{_escape(export_filename)}", "export", "ghost"
        )

    decision_gates_html = _build_decision_gates_html(case_id, case, state)

    evidence_records = _load_evidence(data_dir)
    normalized_evidence = [_normalize_evidence(item) for item in evidence_records]
    evidence_items = [
        item for item in normalized_evidence if str(item.get("case_id") or "") == case_id
    ]
    evidence_rows = []
    for item in evidence_items:
        evidence_id = _escape(item.get("evidence_id") or "")
        state_value = str(item.get("state") or "unlocked")
        is_locked = state_value.lower() == "locked"
        state_badge = _evidence_state_badge(state_value)
        lock_action = ""
        if not is_locked:
            lock_action = (
                f"<form method=\"post\" action=\"/evidence/{evidence_id}/lock\">"
                f"<input type=\"hidden\" name=\"redirect\" value=\"/cases/{_escape(case_id)}\">"
                "<button class=\"btn btn-ghost\" type=\"submit\">"
                f"{_icon_span('lock')}Lock evidence</button>"
                "</form>"
            )
        source_display = (
            _escape(item.get("source_url") or "")
            or _escape(item.get("archive_url") or "")
            or _escape(item.get("file_path") or "")
        )
        row_class = "table-row is-locked" if is_locked else "table-row"
        evidence_rows.append(
            f"<div class=\"{row_class}\">"
            f"<span>{_escape(item.get('capture_type') or '')}</span>"
            f"<span>{source_display}</span>"
            f"<span>{_escape(item.get('captured_at') or '')}</span>"
            f"<span>{state_badge}</span>"
            f"<span>{lock_action}</span>"
            "</div>"
        )
    evidence_rows_html = "".join(evidence_rows)
    evidence_empty_html = ""
    if not evidence_rows_html:
        evidence_empty_html = (
            "<div class=\"callout callout-warn\">"
            "No hay evidencia registrada aun."
            "</div>"
        )
        evidence_rows_html = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin evidencia.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    evidence_form_html = (
        f"<form class=\"panel-form\" method=\"post\" action=\"/cases/{_escape(case_id)}/evidence/add\">"
        "<label for=\"evidence_source\">URL o descripcion</label>"
        "<input id=\"evidence_source\" name=\"source\" type=\"text\" placeholder=\"https://... o descripcion\" required>"
        "<label for=\"evidence_type\">Tipo</label>"
        "<select id=\"evidence_type\" name=\"evidence_type\" required>"
        "<option value=\"\">Selecciona tipo</option>"
        "<option value=\"url\">url</option>"
        "<option value=\"screenshot\">screenshot</option>"
        "<option value=\"document\">document</option>"
        "</select>"
        "<label for=\"evidence_notes\">Notas</label>"
        "<textarea id=\"evidence_notes\" name=\"notes\" rows=\"3\" placeholder=\"Notas opcionales\"></textarea>"
        "<div class=\"muted\">Evidence is immutable once locked.</div>"
        "<button class=\"btn btn-primary\" type=\"submit\">Add Evidence (manual)</button>"
        "</form>"
    )

    findings_records = _load_findings(data_dir)
    matters = _load_matters(data_dir)
    linked_matter = next(
        (m for m in matters if str(m.get("case_id") or "") == case_id),
        None,
    )
    linked_matter_id = str(linked_matter.get("matter_id") or "") if linked_matter else ""
    findings_for_case = _filter_findings_for_scope(
        findings_records,
        client_id=str(case.get("client_id") or ""),
        matter_id=linked_matter_id,
        case_id=case_id,
    )
    findings_for_case.sort(key=lambda item: str(item.get("added_at") or ""), reverse=True)
    findings_html = _render_findings_html(
        findings_for_case,
        client_id=str(case.get("client_id") or ""),
        evidence_counts=_evidence_counts_by_finding(normalized_evidence),
        return_path=f"/cases/{case_id}",
    )

    works = _load_json(_works_path(data_dir), [])
    checklists = _load_checklists(data_dir)
    checklist_record = _latest_checklist(checklists, "case", case_id)
    readiness = _build_readiness(
        scope="case",
        scope_id=case_id,
        client_id=str(case.get("client_id") or ""),
        matter_exists=bool(linked_matter),
        matter_id=linked_matter_id,
        case_id=case_id,
        works=works,
        findings=findings_records,
        evidence=normalized_evidence,
        checklist=checklist_record,
    )
    missing_items = readiness.get("missing") or []
    if missing_items:
        missing_html = "<ul>" + "".join(f"<li>{_escape(item)}</li>" for item in missing_items) + "</ul>"
    else:
        missing_html = "<div class=\"muted\">No missing requirements.</div>"
    readiness_panel_html = (
        "<section class=\"panel\">"
        "<div class=\"section-header\">"
        "<h3>Readiness</h3>"
        "<p class=\"muted\">Ready for Draft Notice requires locked evidence + good-faith checklist.</p>"
        "</div>"
        "<div class=\"panel-grid\">"
        "<div class=\"mini-panel\">"
        "<div class=\"eyebrow\">Ready for Draft Notice</div>"
        f"<div>{'YES' if readiness.get('ready') else 'NO'}</div>"
        "</div>"
        "<div class=\"mini-panel\">"
        "<div class=\"eyebrow\">Missing requirements</div>"
        f"{missing_html}"
        "</div>"
        "</div>"
        "<div class=\"section-header\">"
        "<h4>Good-faith checklist</h4>"
        "</div>"
        f"{_render_good_faith_checklist('case', case_id, str(case.get('client_id') or ''), checklist_record)}"
        "</section>"
    )

    flow_steps = []
    flow_steps.append(
        "<div class=\"flow-step\">"
        "<div class=\"flow-title\">Draft</div>"
        "<div class=\"flow-note\">Datos iniciales y evidencia.</div>"
        "</div>"
    )
    flow_steps.append(
        "<div class=\"flow-step\">"
        "<div class=\"flow-title\">In review</div>"
        "<div class=\"flow-note\">Revision legal y good-faith.</div>"
        "</div>"
    )
    flow_steps.append(
        "<div class=\"flow-step\">"
        "<div class=\"flow-title\">Approved</div>"
        "<div class=\"flow-note\">Aprobacion documentada.</div>"
        "</div>"
    )
    flow_steps.append(
        "<div class=\"flow-step\">"
        "<div class=\"flow-title\">Sent</div>"
        "<div class=\"flow-note\">Envio manual registrado.</div>"
        "</div>"
    )

    decision_cards = []
    for key, value in (case.get("decisions") or {}).items():
        decision_cards.append(
            "<div class=\"kv-card\">"
            f"<div class=\"kv-title\">{_escape(key.replace('_', ' ').title())}</div>"
            f"<div class=\"kv-value\">{_escape(value)}</div>"
            "</div>"
        )
    if not decision_cards:
        decision_cards.append(
            "<div class=\"kv-card\">"
            "<div class=\"kv-title\">Sin decisiones</div>"
            "<div class=\"kv-value\">Pendiente de revision legal.</div>"
            "</div>"
        )

    timeline_html = ""
    timeline_rows = []
    for item in case.get("timeline") or []:
        timeline_rows.append(
            "<div class=\"timeline-item\">"
            f"<div class=\"timeline-title\">{_escape(item.get('label') or '')}</div>"
            f"<div class=\"timeline-date\">{_escape(item.get('date') or '')}</div>"
            f"<div class=\"timeline-note\">{_escape(item.get('detail') or '')}</div>"
            "</div>"
        )
    timeline_html = "".join(timeline_rows) or (
        "<div class=\"empty-state\">Sin acciones registradas.</div>"
    )

    flash_html = _flash(**flash) if flash else ""
    ready_for_notice = bool(readiness.get("ready"))
    if ready_for_notice:
        prepare_notice_button_html = "<button class=\"btn btn-primary\" type=\"button\">Preparar aviso</button>"
        export_button_html = (
            f"<form method=\"post\" action=\"/cases/{_escape(case_id)}/export\">"
            "<button class=\"btn btn-secondary\" type=\"submit\">"
            f"{_icon_span('export')}Generate export</button>"
            "</form>"
        )
    else:
        prepare_notice_button_html = (
            "<button class=\"btn btn-primary\" type=\"button\" disabled "
            "title=\"Complete readiness requirements first.\">Preparar aviso</button>"
        )
        export_button_html = (
            f"<form method=\"post\" action=\"/cases/{_escape(case_id)}/export\">"
            "<button class=\"btn btn-secondary\" type=\"submit\" disabled "
            "title=\"Complete readiness requirements first.\">"
            f"{_icon_span('export')}Generate export</button>"
            "</form>"
        )
    content = _template_renderer().render(
        "case_detail.html",
        {
            "flash_html": _mark_safe(flash_html),
            "case_title": case.get("title"),
            "case_id": case_id,
            "client_name": case.get("client_name"),
            "case_status_badge_html": _mark_safe(status_badge),
            "approval_banner_html": _mark_safe(approval_banner),
            "flow_steps_html": _mark_safe("".join(flow_steps)),
            "decision_cards_html": _mark_safe("".join(decision_cards)),
            "timeline_html": _mark_safe(timeline_html),
            "prepare_notice_button_html": _mark_safe(prepare_notice_button_html),
            "request_approval_button_html": _mark_safe(
                "<button class=\"btn btn-secondary\" type=\"button\">"
                f"{_icon_span('approve')}Solicitar aprobacion</button>"
            ),
            "counter_notice_button_html": _mark_safe(
                "<button class=\"btn btn-ghost\" type=\"button\">Registrar contraaviso</button>"
            ),
            "export_download_html": _mark_safe(export_download_html),
            "export_button_html": _mark_safe(export_button_html),
            "decision_gates_html": _mark_safe(decision_gates_html),
            "readiness_panel_html": _mark_safe(readiness_panel_html),
            "findings_html": _mark_safe(findings_html),
            "evidence_rows_html": _mark_safe(evidence_rows_html),
            "evidence_empty_html": _mark_safe(evidence_empty_html),
            "evidence_form_html": _mark_safe(evidence_form_html),
        },
    )

    body = _render_layout(
        "Detalle de caso",
        "Flujo del caso y decisiones clave.",
        content,
        f"/cases/{case_id}",
        [("Casos", "/cases"), (case.get("title"), None)],
    )
    return ResponseData(body)


def _handle_case_export(case_id: str) -> ResponseData:
    ctx = _base_context()
    data_dir = Path(ctx["data_dir"])
    org_id = _case_export_org_id()
    if not org_id or not case_export.export_enabled():
        return ResponseData(
            "", status=302, headers=[("Location", f"/cases/{case_id}?flash=case_export_failed")]
        )

    try:
        export_path = _generate_case_export(data_dir, case_id, org_id)
    except Exception:
        return ResponseData(
            "", status=302, headers=[("Location", f"/cases/{case_id}?flash=case_export_failed")]
        )

    state, _clients_raw, _works_raw = _load_ui_state()
    case = next((c for c in state["cases"] if c.get("case_id") == case_id), None)
    _append_audit_event(
        data_dir,
        action="case.export",
        client_id=str(case.get("client_id") or "") if case else "",
        mode="case",
        meta={"case_id": case_id, "export_path": str(export_path)},
    )

    return ResponseData(
        "", status=302, headers=[("Location", f"/cases/{case_id}?flash=case_exported")]
    )


def _render_evidence_page() -> ResponseData:
    state, _clients_raw, _works_raw = _load_ui_state()
    rows = []
    for item in state["evidence"]:
        state_value = str(item.get("state") or "unlocked")
        is_locked = state_value.lower() == "locked"
        row_class = "table-row is-locked" if is_locked else "table-row"
        rows.append(
            f"<div class=\"{row_class}\">"
            f"<span><a href=\"/cases/{_escape(item.get('case_id') or '')}\">{_escape(item.get('case_id') or '')}</a></span>"
            f"<span>{_escape(item.get('evidence_id') or '')}</span>"
            f"<span>{_escape(item.get('hash') or '')}</span>"
            f"<span>{_escape(item.get('captured_at') or '')}</span>"
            f"<span>{_evidence_state_badge(state_value)}</span>"
            "</div>"
        )
    evidence_rows = "".join(rows)
    empty_state_html = ""
    if not evidence_rows:
        empty_state_html = (
            "<div class=\"callout callout-warn\">"
            "No hay evidencia registrada aun."
            "</div>"
        )
        evidence_rows = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin evidencia.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    content = _template_renderer().render(
        "evidence.html",
        {
            "evidence_rows_html": _mark_safe(evidence_rows),
            "empty_state_html": _mark_safe(empty_state_html),
        },
    )
    body = _render_layout(
        "Evidencia",
        "Inventario de capturas y estados de bloqueo.",
        content,
        "/evidence",
        [("Evidencia", None)],
    )
    return ResponseData(body)


def _render_approvals_page() -> ResponseData:
    state, _clients_raw, _works_raw = _load_ui_state()
    rows = []
    for item in state["approvals"]:
        rows.append(
            "<div class=\"table-row\">"
            f"<span><a href=\"/cases/{_escape(item.get('case_id') or '')}\">{_escape(item.get('case_id') or '')}</a></span>"
            f"<span>{_escape(item.get('client_name') or '')}</span>"
            f"<span>{_escape(item.get('requested_by') or '')}</span>"
            f"<span>{_escape(item.get('age') or '')}</span>"
            f"<span>{_escape(item.get('status') or '')}</span>"
            "</div>"
        )
    approvals_rows = "".join(rows)
    empty_state_html = ""
    if not approvals_rows:
        empty_state_html = (
            "<div class=\"callout callout-warn\">"
            "No hay aprobaciones pendientes."
            "</div>"
        )
        approvals_rows = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin items.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    content = _template_renderer().render(
        "approvals.html",
        {
            "approvals_rows_html": _mark_safe(approvals_rows),
            "empty_state_html": _mark_safe(empty_state_html),
        },
    )
    body = _render_layout(
        "Aprobaciones",
        "Cola de aprobaciones legales.",
        content,
        "/approvals",
        [("Aprobaciones", None)],
    )
    return ResponseData(body)


def _render_alerts_page() -> ResponseData:
    state, _clients_raw, _works_raw = _load_ui_state()
    rows = []
    for item in state["alerts"]:
        status = _escape(item.get("status") or "")
        badge = _status_badge("Vencido" if status == "overdue" else "Proximo", "blocked" if status == "overdue" else "warn")
        rows.append(
            "<div class=\"table-row\">"
            f"<span><a href=\"/cases/{_escape(item.get('case_id') or '')}\">{_escape(item.get('case_id') or '')}</a></span>"
            f"<span>{_escape(item.get('client_name') or '')}</span>"
            f"<span>{_escape(item.get('label') or '')}</span>"
            f"<span>{_escape(item.get('due_date') or '')}</span>"
            f"<span>{badge}</span>"
            "</div>"
        )
    alerts_rows = "".join(rows)
    empty_state_html = ""
    if not alerts_rows:
        empty_state_html = (
            "<div class=\"callout callout-warn\">"
            "No hay alertas activas."
            "</div>"
        )
        alerts_rows = (
            "<div class=\"table-row\">"
            "<span class=\"muted\">Sin alertas.</span>"
            "<span>--</span><span>--</span><span>--</span><span>--</span>"
            "</div>"
        )

    content = _template_renderer().render(
        "alerts.html",
        {
            "alerts_rows_html": _mark_safe(alerts_rows),
            "empty_state_html": _mark_safe(empty_state_html),
        },
    )
    body = _render_layout(
        "Alertas",
        "Deadlines vencidos y proximos.",
        content,
        "/alerts",
        [("Alertas", None)],
    )
    return ResponseData(body)


def _render_help_page() -> ResponseData:
    content = _template_renderer().render("help.html", {})
    body = _render_layout(
        "Ayuda",
        "Guia rapida del flujo DMCA.",
        content,
        "/help",
        [("Ayuda", None)],
    )
    return ResponseData(body)


# ─────────────────────────────────────────────────────────────
# Flask wiring
# ─────────────────────────────────────────────────────────────

class UIApp:
    def __init__(self) -> None:
        self._flask_app = self._build_flask_app() if HAS_FLASK else None

    def _build_flask_app(self) -> Flask:
        app = Flask(__name__)

        @app.route("/", methods=["GET"])
        def home() -> FlaskResponse:
            r = _render_dashboard()
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/favicon.ico", methods=["GET"])
        def favicon() -> FlaskResponse:
             return FlaskResponse("", status=204)


        @app.route("/cases", methods=["GET"])
        def cases() -> FlaskResponse:
            client_filter = request.args.get("client", "") if request else ""
            status_filter = request.args.get("status", "") if request else ""
            r = _render_cases_page(client_filter=client_filter, status_filter=status_filter)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/cases/<case_id>", methods=["GET"])
        def case_detail(case_id: str) -> FlaskResponse:
            flash_key = request.args.get("flash") if request else None
            flash = _cases_flash_from_query(flash_key)
            r = _render_case_detail(case_id, flash=flash)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/cases/<case_id>/export", methods=["POST"])
        def case_export(case_id: str) -> FlaskResponse:
            r = _handle_case_export(case_id)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/cases/<case_id>/evidence/add", methods=["POST"])
        def case_evidence_add(case_id: str) -> FlaskResponse:
            r = _handle_evidence_add(
                case_id=case_id,
                form=request.form,
                redirect_path=f"/cases/{case_id}",
            )
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters", methods=["GET"])
        def matters() -> FlaskResponse:
            client_filter = request.args.get("client_id", "") if request else ""
            status_filter = request.args.get("status", "") if request else ""
            query = request.args.get("q", "") if request else ""
            r = _render_matters_page(
                client_filter=client_filter, status_filter=status_filter, query=query
            )
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters/new", methods=["GET", "POST"])
        def matter_new() -> FlaskResponse:
            if request.method == "POST":
                r = _handle_matter_create(request.form)
                if r.status == 302:
                    return redirect(dict(r.headers)["Location"])
                return FlaskResponse(r.body, r.status, r.headers)
            client_id = request.args.get("client_id", "") if request else ""
            r = _render_matter_new(selected_client_id=client_id)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters/<matter_id>", methods=["GET"])
        def matter_detail(matter_id: str) -> FlaskResponse:
            flash_key = request.args.get("flash") if request else None
            export_path = request.args.get("export_path", "") if request else ""
            flash = _matters_flash_from_query(flash_key)
            r = _render_matter_detail(matter_id, flash=flash, export_path=export_path)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters/<matter_id>/update", methods=["POST"])
        def matter_update(matter_id: str) -> FlaskResponse:
            r = _handle_matter_update(matter_id, request.form)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters/<matter_id>/export", methods=["POST"])
        def matter_export(matter_id: str) -> FlaskResponse:
            r = _handle_matter_export(matter_id)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters/<matter_id>/evidence/add", methods=["POST"])
        def matter_evidence_add(matter_id: str) -> FlaskResponse:
            r = _handle_evidence_add(
                matter_id=matter_id,
                form=request.form,
                redirect_path=f"/matters/{matter_id}",
            )
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/matters/<matter_id>/create-case", methods=["POST"])
        def matter_create_case(matter_id: str) -> FlaskResponse:
            r = _handle_matter_create_case(matter_id)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/exports/<filename>", methods=["GET"])
        def export_download(filename: str) -> FlaskResponse:
            r = _render_export_download(filename)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/evidence/<evidence_id>/lock", methods=["POST"])
        def evidence_lock(evidence_id: str) -> FlaskResponse:
            r = _handle_evidence_lock(evidence_id, request.form)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/checklists/<scope>/<scope_id>/complete", methods=["POST"])
        def checklist_complete(scope: str, scope_id: str) -> FlaskResponse:
            r = _handle_checklist_complete(scope, scope_id, request.form)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients", methods=["GET"])
        def clients():
            query = request.args.get("q", "") if request else ""
            show_archived_raw = request.args.get("show_archived", "") if request else ""
            show_archived = str(show_archived_raw).lower() in {"1", "true", "yes", "on"}
            flash_key = request.args.get("flash") if request else None
            flash = _clients_flash_from_query(flash_key)
            r = _render_clients_list(query=query, flash=flash, show_archived=show_archived)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/new", methods=["GET", "POST"])
        def client_new():
            if request.method == "POST":
                r = _handle_client_create(request.form)
                if r.status == 302:
                    return redirect(dict(r.headers)["Location"])
                return FlaskResponse(r.body, r.status, r.headers)
            r = _render_client_new()
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>", methods=["GET"])
        def client_detail(client_id: str):
            flash_key = request.args.get("flash") if request else None
            flash = _clients_flash_from_query(flash_key)
            r = _render_client_detail(client_id, flash=flash)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/standing", methods=["POST"])
        def client_standing_update(client_id: str):
            r = _handle_client_standing_update(client_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/action/add-work", methods=["POST"])
        def client_add_work():
            r = _handle_client_add_work(request.form)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt", methods=["GET"])
        def client_hunt(client_id: str):
            flash_key = request.args.get("flash") if request else None
            flash = _hunt_flash_from_query(flash_key)
            r = _render_client_hunt(client_id, flash=flash)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt/run", methods=["POST"])
        def client_hunt_run(client_id: str):
            r = _handle_client_hunt_run(client_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt/search", methods=["POST"])
        def client_hunt_search(client_id: str):
            r = _handle_client_hunt_search(client_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt/finding/add", methods=["POST"])
        def client_hunt_add_finding(client_id: str):
            r = _handle_client_hunt_add_finding(client_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt/complete", methods=["POST"])
        def client_hunt_complete(client_id: str):
            r = _handle_client_hunt_complete(client_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt/promote", methods=["POST"])
        def client_hunt_promote(client_id: str):
            r = _handle_client_hunt_promote(client_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/hunt/finding/<finding_id>/evidence/new", methods=["GET", "POST"])
        def evidence_capture(client_id: str, finding_id: str):
            if request.method == "POST":
                r = _handle_evidence_capture_submit(
                    client_id,
                    finding_id,
                    form=request.form,
                    files=request.files,
                )
                if r.status == 302:
                    return redirect(dict(r.headers)["Location"])
                return FlaskResponse(r.body, r.status, r.headers)
            return_path = request.args.get("return", "") if request else ""
            matter_id = request.args.get("matter_id", "") if request else ""
            case_id = request.args.get("case_id", "") if request else ""
            r = _render_evidence_capture(
                client_id,
                finding_id,
                return_path=_safe_redirect_path(return_path, f"/clients/{client_id}/hunt"),
                matter_id=matter_id,
                case_id=case_id,
            )
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/hunt/<run_id>/lock", methods=["POST"])
        def hunt_lock(run_id: str):
            r = _handle_hunt_lock(run_id, request.form)
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/remove", methods=["POST"])
        def client_remove(client_id: str):
            r = _handle_client_remove(client_id, request.form)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/clients/<client_id>/restore", methods=["POST"])
        def client_restore(client_id: str):
            r = _handle_client_restore(client_id)
            if r.status == 302:
                return redirect(dict(r.headers)["Location"])
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/evidence", methods=["GET"])
        def evidence() -> FlaskResponse:
            r = _render_evidence_page()
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/approvals", methods=["GET"])
        def approvals() -> FlaskResponse:
            r = _render_approvals_page()
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/alerts", methods=["GET"])
        def alerts() -> FlaskResponse:
            r = _render_alerts_page()
            return FlaskResponse(r.body, r.status, r.headers)

        @app.route("/help", methods=["GET"])
        def help_page() -> FlaskResponse:
            r = _render_help_page()
            return FlaskResponse(r.body, r.status, r.headers)

        return app

    def run(self, host="127.0.0.1", port=5000) -> None:
        self._flask_app.run(host=host, port=port, debug=False)


def main() -> int:
    UIApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
