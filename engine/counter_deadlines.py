"""Counter-notice deadline workflow helpers."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, TYPE_CHECKING

from engine import deadlines, deadline_store
if TYPE_CHECKING:
    from engine.counter_notice import DMCACounterNotice


DEFAULT_DEADLINE_TYPE = "REINSTATEMENT_10_14_BD"


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in {"1", "true", "yes"}


def counter_workflow_enabled() -> bool:
    return _env_flag("COUNTER_WORKFLOW_ENABLED", "false")


def _normalize_policy(policy: Dict[str, Any]) -> Dict[str, Any]:
    normalized = dict(policy)
    normalized["deadline_mode"] = "business_days"
    return normalized


def create_reinstatement_deadline(
    counter_notice: "DMCACounterNotice",
    actor_id: str,
    *,
    base_dir: str = "data",
) -> Optional[Dict[str, Any]]:
    if not counter_workflow_enabled():
        return None
    if counter_notice.state != "received":
        return None

    policy = _normalize_policy(deadlines.get_policy_for_provider(counter_notice.provider_id))
    window = deadlines.compute_restoration_window(
        counter_notice.received_at,
        counter_notice.forwarded_to_rightsholder_at,
        policy,
    )
    due_at = window.get("latest_at")
    if not due_at:
        return None

    return deadline_store.create_deadline(
        counter_notice_id=counter_notice.counter_notice_id,
        deadline_type=DEFAULT_DEADLINE_TYPE,
        due_at=due_at,
        actor_id=actor_id,
        base_dir=base_dir,
        notice_id=counter_notice.original_notice_id,
        provider_id=counter_notice.provider_id,
        meta={
            "restoration_window": window,
            "policy": policy,
            "estimated_from": window.get("estimated_from"),
        },
    )
