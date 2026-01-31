"""Reusable helpers for legal assertion payloads used across workflow tests."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _default_checklist() -> List[Dict[str, Any]]:
    return [
        {"item": "authority_confirmed", "confirmed": True},
        {"item": "evidence_reviewed", "confirmed": True},
        {"item": "fair_use_considered", "confirmed": True},
    ]


def canonical_legal_assertions(
    standing_basis: Optional[str] = None,
    risk_flag: bool = False,
    override_timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a minimal legal assertions payload suitable for tests."""
    base_timestamp = override_timestamp or datetime(2026, 1, 20, 14, 0, 0, tzinfo=timezone.utc).isoformat()
    payload: Dict[str, Any] = {
        "standing_basis": standing_basis
        or "Client holds exclusive rights by signed licensing agreement dated 2026-01-10T00:00:00Z.",
        "good_faith_checklist": _default_checklist(),
        "fair_use_risk_flag": risk_flag,
    }
    if risk_flag:
        payload["fair_use_override"] = {
            "actor_id": "attorney-0001",
            "reason": "Attorney reviewed potential fair use and confirmed takedown.",
            "timestamp": base_timestamp,
        }
    return payload
