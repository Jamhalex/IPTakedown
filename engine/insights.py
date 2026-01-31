"""Continuous improvement insights (future-only)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _insights_dir() -> Path:
    path = _root_dir() / "data" / "insights"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _insights_path() -> Path:
    return _insights_dir() / "insights.jsonl"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_insight(insight: Dict[str, Any]) -> None:
    evidence_refs = insight.get("evidence_refs")
    if not isinstance(evidence_refs, list) or not evidence_refs:
        raise ValueError("insight.evidence_refs must be a non-empty list.")
    approval = insight.get("approval") or {}
    if not approval.get("approved_by"):
        raise ValueError("insight.approval.approved_by is required.")
    if not approval.get("approved_at"):
        raise ValueError("insight.approval.approved_at is required.")


def record_insight(insight_json: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
    if not isinstance(insight_json, dict):
        raise ValueError("insight_json must be a JSON object.")
    insight = dict(insight_json)
    _validate_insight(insight)
    if insight.get("applies_to") and insight.get("applies_to") != "future_only":
        raise ValueError("insight.applies_to must be future_only.")
    insight["applies_to"] = "future_only"
    insight["recorded_at"] = _now_iso()
    insight["recorded_by"] = actor_id

    path = _insights_path()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(insight, sort_keys=True, ensure_ascii=True))
        handle.write("\n")
    return insight


def list_insights() -> List[Dict[str, Any]]:
    path = _insights_path()
    if not path.exists():
        return []
    insights: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                insights.append(payload)
    insights.sort(key=lambda item: item.get("recorded_at") or "")
    return insights
