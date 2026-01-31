"""Shared payload build helpers for adapters and exports."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Dict, Optional

from engine import adapter_selector, audit_logger, notice_store
from engine import provider_registry, review_packet


def _assert_state(notice: Dict[str, Any], preview: bool) -> None:
    allowed = (
        {"draft", "in_review", "signed", "official", "approved"}
        if preview
        else {"official", "approved"}
    )
    if notice.get("state") not in allowed:
        raise ValueError(f"Notice state must be one of {sorted(allowed)}.")


def build_payload_context(
    notice_id: str, method: str, preview: bool
) -> Dict[str, Any]:
    notice = notice_store.load_notice(notice_id)
    _assert_state(notice, preview)

    provider_id = (notice.get("provider_routing") or {}).get("provider_id")
    if not provider_id:
        raise ValueError("provider_id is required in provider_routing.")

    provider = provider_registry.load_provider(provider_id)
    adapter_record, adapter = adapter_selector.get_adapter(provider_id, method)
    adapter_result = adapter.transform(notice, provider)
    packet = review_packet.build_review_packet(notice, provider, adapter_result, preview)

    return {
        "notice": notice,
        "provider": provider,
        "adapter_record": adapter_record,
        "adapter_result": adapter_result,
        "review_packet": packet,
    }


def _as_dict(value: Any) -> Dict[str, Any]:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return dict(value)
    raise TypeError("value must be a dataclass or dict")


def _find_adapter_record(adapter_id: str) -> Optional[Dict[str, Any]]:
    if not adapter_id:
        return None
    try:
        records = adapter_selector._load_registry()
    except Exception:
        return None
    for record in records:
        if record.get("adapter_id") == adapter_id:
            return record
    return None


def build_payload(
    notice: Dict[str, Any],
    provider: Dict[str, Any],
    actor_id: str = "system",
    base_dir: str = "data",
) -> Dict[str, Any]:
    notice_dict = _as_dict(notice)
    provider_dict = _as_dict(provider)

    if notice_dict.get("state") != "approved":
        raise ValueError("Notice must be approved before building payload.")
    if not notice_dict.get("approved_by"):
        raise ValueError("approved_by is required for approved notice payloads.")

    routing = notice_dict.get("provider_routing") or {}
    routing_override = routing.get("override") or {}
    provider_override = notice_dict.get("provider_override") or {}
    if not isinstance(provider_override, dict):
        provider_override = {}

    adapter_record = None
    method = None
    adapter_id_override = provider_override.get("adapter") or provider_override.get("adapter_id")
    if adapter_id_override:
        adapter_record = _find_adapter_record(str(adapter_id_override))
        if adapter_record:
            method = adapter_record.get("method")

    if not method:
        method = (
            provider_override.get("selected_submission_method")
            or provider_override.get("method")
            or routing_override.get("selected_submission_method")
        )

    if not method:
        methods = provider_dict.get("submission_methods") or []
        if isinstance(methods, list) and methods:
            method = methods[0]

    if not method:
        method = "email"

    if adapter_record:
        adapter = adapter_selector.load_adapter(adapter_record)
    else:
        provider_id = provider_dict.get("provider_id") or routing.get("provider_id")
        adapter_record, adapter = adapter_selector.get_adapter(provider_id, method)

    destination = provider_override.get("destination")
    if destination and method == "email":
        provider_dict = dict(provider_dict)
        provider_dict["contact_email"] = destination

    adapter_result = adapter.transform(notice_dict, provider_dict)

    audit_logger.append_event(
        actor_id=actor_id,
        action="PAYLOAD_BUILT",
        before={},
        after={
            "notice_id": notice_dict.get("notice_id"),
            "adapter_id": adapter_result.adapter_id,
        },
        meta={
            "notice_id": notice_dict.get("notice_id"),
            "adapter_id": adapter_result.adapter_id,
            "method": method,
            "provider_id": provider_dict.get("provider_id"),
            "base_dir": base_dir,
        },
    )
    return adapter_result.payload
