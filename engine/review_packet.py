"""Build attorney review packets for transformed notices."""

from __future__ import annotations

from typing import Any, Dict, List


def _get_value(obj: Any, field: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(field, default)
    return getattr(obj, field, default)


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    return value.__dict__


def _extract_item_hashes(evidence: Dict[str, Any]) -> List[str]:
    items = evidence.get("item_hashes")
    if items is None:
        items = evidence.get("items")
    if items is None:
        return []
    if isinstance(items, list):
        return [str(item) for item in items]
    return [str(items)]


def build_review_packet(
    notice: Any, provider: Any, adapter_result: Any, preview: bool
) -> Dict[str, Any]:
    notice_dict = _as_dict(notice)
    provider_dict = _as_dict(provider)
    adapter_dict = _as_dict(adapter_result)

    provider_routing = dict(notice_dict.get("provider_routing", {}) or {})
    override = provider_routing.get("override") or {}
    override_reason = str(override.get("reason", "")).strip() if override else ""

    evidence = dict(notice_dict.get("evidence_package", {}) or {})
    evidence_state = evidence.get("state")

    readiness = {
        "ready_for_signature": bool(
            preview and notice_dict.get("state") in {"draft", "in_review"}
        ),
        "ready_for_official_promotion": notice_dict.get("state") == "signed",
        "ready_for_approval": bool(
            notice_dict.get("state") == "official"
            and evidence_state == "locked"
            and (
                provider_routing.get("resolution_status") == "provider_confirmed"
                or override_reason
            )
        ),
    }

    packet = {
        "notice_id": notice_dict.get("notice_id"),
        "matter_id": notice_dict.get("matter_id"),
        "state": notice_dict.get("state"),
        "provider_routing": {
            "provider_id": provider_routing.get("provider_id"),
            "resolution_status": provider_routing.get("resolution_status"),
            "override_reason": override_reason or None,
        },
        "provider": {
            "provider_id": provider_dict.get("provider_id"),
            "legal_name": provider_dict.get("legal_name"),
        },
        "evidence_summary": {
            "state": evidence_state,
            "lock_hash": evidence.get("lock_hash"),
            "item_hashes": _extract_item_hashes(evidence),
        },
        "adapter": {
            "adapter_id": adapter_dict.get("adapter_id"),
            "version": adapter_dict.get("adapter_version"),
        },
        "payload_preview": adapter_dict.get("payload"),
        "transformation_log": list(adapter_dict.get("transformation_log", []) or []),
        "warnings": list(adapter_dict.get("warnings", []) or []),
        "redactions": list(adapter_dict.get("redactions", []) or []),
        "readiness": readiness,
    }

    if preview:
        packet["draft_preview"] = True
        packet["draft_label"] = "DRAFT_PREVIEW"

    return packet
