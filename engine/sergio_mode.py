"""Sergio mode helpers for lawyer-friendly notice summaries."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import evidence_engine, readiness_check


def _load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if isinstance(payload, dict):
            return payload
    except Exception:
        return None
    return None


def _load_notice(notice_id: str, base_dir: str) -> Dict[str, Any]:
    base_path = Path(base_dir)
    notices_dir = base_path / "notices"
    if not notices_dir.exists():
        raise FileNotFoundError(f"Notice not found: {notice_id}")
    official = notices_dir / f"{notice_id}__official.json"
    draft = notices_dir / f"{notice_id}.json"
    for path in (official, draft):
        if path.exists():
            record = _load_json(path)
            if record:
                return record
    raise FileNotFoundError(f"Notice not found: {notice_id}")


def _parse_iso8601(value: str) -> Optional[datetime]:
    if not value:
        return None
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_expired(expires_at: Optional[str]) -> bool:
    parsed = _parse_iso8601(expires_at or "")
    if not parsed:
        return False
    return parsed < datetime.now(timezone.utc)


def _load_authorities(base_dir: str) -> List[Dict[str, Any]]:
    path = Path(base_dir) / "rights" / "authorities.json"
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if isinstance(payload, list):
            return [entry for entry in payload if isinstance(entry, dict)]
    except Exception:
        return []
    return []


def _authority_status(authority_id: Optional[str], base_dir: str) -> Dict[str, Optional[str]]:
    if not authority_id:
        return {"status": "missing", "reason": "authority_id not provided"}
    authorities = _load_authorities(base_dir)
    if not authorities:
        return {"status": "missing", "reason": "authority registry not available"}
    match = next(
        (entry for entry in authorities if entry.get("authority_id") == authority_id), None
    )
    if not match:
        return {"status": "missing", "reason": "authority not found"}
    expires_at = match.get("expires_at")
    if expires_at and _is_expired(expires_at):
        return {"status": "expired", "reason": f"expired at {expires_at}"}
    return {"status": "valid", "reason": None, "expires_at": expires_at}


def _timeline_events(base_dir: str, notice_id: str) -> List[Dict[str, Any]]:
    path = Path(base_dir) / "audit.log"
    if not path.exists():
        return []
    events: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if _event_references_notice(event, notice_id):
                events.append(event)
    events.sort(key=_event_sort_key)
    return events


def _event_references_notice(event: Dict[str, Any], notice_id: str) -> bool:
    if not notice_id:
        return False
    for section in ("meta", "before", "after"):
        payload = event.get(section)
        if not isinstance(payload, dict):
            continue
        value = payload.get("notice_id")
        if str(value or "") == notice_id:
            return True
    return False


def _event_sort_key(event: Dict[str, Any]) -> Any:
    timestamp = str(event.get("timestamp") or "")
    parsed = _parse_iso8601(timestamp)
    return parsed or timestamp


def _find_send_intent(base_dir: str, notice_id: str) -> Optional[Dict[str, Any]]:
    sends_dir = Path(base_dir) / "sends"
    if not sends_dir.exists():
        return None
    intents: List[Dict[str, Any]] = []
    for path in sorted(sends_dir.glob("*.json")):
        payload = _load_json(path)
        if not payload:
            continue
        if str(payload.get("notice_id") or "") != notice_id:
            continue
        intents.append(payload)
    if not intents:
        return None
    for intent in intents:
        if str(intent.get("status") or "").lower() == "queued":
            return intent
    return intents[-1]


def _send_intent_summary(intent: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not intent:
        return None
    payload_hash = intent.get("payload_hash_sha256") or intent.get("payload_hash")
    return {
        "status": intent.get("status"),
        "send_id": intent.get("send_id"),
        "payload_hash": payload_hash,
        "routed_method": intent.get("routed_method"),
        "routed_destination": intent.get("routed_destination"),
        "provider_id": intent.get("provider_id"),
    }


def _readiness_summary(base_dir: str) -> Dict[str, Any]:
    data = readiness_check.run_readiness_check(base_dir=base_dir)
    status = str(data.get("status") or "PASS")
    findings = data.get("findings") or []
    reasons: List[str] = []
    for entry in findings:
        detail = entry.get("detail")
        severity = entry.get("severity")
        if severity and detail:
            reasons.append(f"{severity}: {detail}")
        elif detail:
            reasons.append(detail)
    return {"status": status, "reasons": reasons, "findings": findings}


def _determine_next_action(
    state: str,
    readiness_status: str,
    evidence_ids: List[str],
    evidence_locked: bool,
    send_intent: Optional[Dict[str, Any]],
) -> tuple[str, str]:
    hints = {
        "collect_evidence": "Collect and lock evidence before continuing the notice.",
        "move_to_review": "Send this notice for attorney review once evidence is ready.",
        "approve": "Approve the notice now that readiness gates are clear.",
        "press_send": "Press send to create a transmission intent.",
        "confirm_send": "Confirm the queued send intent after live transmission.",
        "done": "The notice is sent; no further actions are required.",
        "needs_attention": "Address readiness warnings before moving forward.",
    }
    if not evidence_ids or not evidence_locked:
        return "collect_evidence", hints["collect_evidence"]
    normalized_state = (state or "").lower()
    if normalized_state == "draft":
        return "move_to_review", hints["move_to_review"]
    if normalized_state == "in_review":
        if readiness_status != "PASS":
            return "needs_attention", hints["needs_attention"]
        return "approve", hints["approve"]
    if normalized_state == "approved":
        if send_intent and str(send_intent.get("status") or "").lower() == "queued":
            return "confirm_send", hints["confirm_send"]
        return "press_send", hints["press_send"]
    if normalized_state == "sent":
        return "done", hints["done"]
    return "needs_attention", hints["needs_attention"]


def build_case_summary(
    notice_id: str, actor_id: str = "system", base_dir: str = "data"
) -> Dict[str, Any]:
    if not notice_id:
        raise ValueError("notice_id is required.")
    notice = _load_notice(notice_id, base_dir)
    readiness = _readiness_summary(base_dir)
    evidence_package = notice.get("evidence_package") or {}
    evidence_ids = [
        str(item)
        for item in (evidence_package.get("evidence_ids") or [])
        if str(item).strip()
    ]
    locked_count = 0
    evidence_locked = True
    if evidence_ids:
        for evidence_id in evidence_ids:
            if evidence_engine.is_locked(evidence_id, base_dir=base_dir):
                locked_count += 1
        evidence_locked = evidence_engine.verify_locked(
            evidence_ids, base_dir=base_dir
        )
    else:
        evidence_locked = False
    intent = _find_send_intent(base_dir, notice_id)
    intent_summary = _send_intent_summary(intent)
    readiness_status = readiness.get("status") or "PASS"
    next_action, next_action_hint = _determine_next_action(
        state=str(notice.get("state") or "").lower(),
        readiness_status=readiness_status,
        evidence_ids=evidence_ids,
        evidence_locked=evidence_locked,
        send_intent=intent_summary,
    )
    routing = notice.get("provider_routing") or {}
    summary = {
        "notice_id": notice_id,
        "current_state": notice.get("state"),
        "readiness": {
            "status": readiness_status,
            "reasons": readiness.get("reasons"),
        },
        "evidence_status": {
            "total": len(evidence_ids),
            "locked_count": locked_count,
            "all_locked": bool(evidence_locked),
            "missing": not evidence_ids,
        },
        "authority_status": _authority_status(notice.get("authority_id"), base_dir),
        "routing_summary": {
            "provider_id": routing.get("provider_id"),
            "resolution_status": routing.get("resolution_status"),
            "provider_identifier": routing.get("provider_identifier"),
            "routed_method": routing.get("routed_method"),
            "routed_destination": routing.get("routed_destination"),
        },
        "send_intent_status": intent_summary,
        "timeline": _timeline_events(base_dir, notice_id),
        "next_action": next_action,
        "next_action_hint": next_action_hint,
        "actor_id": actor_id,
    }
    return summary
