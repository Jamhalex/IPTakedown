"""Audit defense pack generation (read-only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine import counter_notice_store, evidence_engine, notice_store, transmission_store


@dataclass
class DefensePack:
    target_id: str
    target_type: str
    generated_at: str
    notices: List[Dict[str, Any]]
    transmissions: List[Dict[str, Any]]
    counter_notices: List[Dict[str, Any]]
    timeline: List[Dict[str, Any]]
    actors: List[str]
    warnings: List[str]
    evidence_summary: Dict[str, Any] = field(default_factory=dict)
    evidence_ids: List[str] = field(default_factory=list)


NOTICE_ACTION_STATES = {
    "build_canonical_notice": "draft",
    "NOTICE_SUBMITTED_FOR_REVIEW": "in_review",
    "NOTICE_REJECTED": "rejected",
    "NOTICE_SIGNED": "signed",
    "NOTICE_PROMOTED_TO_OFFICIAL": "official",
    "NOTICE_APPROVED": "approved",
    "NOTICE_SENT": "sent",
}


def _root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _data_dir() -> Path:
    return _root_dir() / "data"


def _audit_log_path() -> Path:
    return _data_dir() / "audit.log"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def _load_json(path: Path, warnings: List[str]) -> Optional[Dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            warnings.append(f"Malformed JSON object at {path}")
            return None
        return payload
    except Exception:
        warnings.append(f"Failed to parse JSON at {path}")
        return None


def _load_jsonl(path: Path, warnings: List[str]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for idx, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                warnings.append(f"Malformed JSONL at {path}:{idx}")
                continue
            if not isinstance(payload, dict):
                warnings.append(f"Malformed JSON object at {path}:{idx}")
                continue
            records.append(payload)
    return records


def _load_evidence_index(data_dir: Path, warnings: List[str]) -> Dict[str, Any]:
    path = data_dir / "evidence" / "index.json"
    if not path.exists():
        return {}
    payload = _load_json(path, warnings)
    if payload is None:
        return {}
    return payload if isinstance(payload, dict) else {}


def _summarize_evidence(index_payload: Dict[str, Any]) -> Dict[str, Any]:
    locked = 0
    for record in index_payload.values():
        if isinstance(record, dict) and record.get("locked") is True:
            locked += 1
    total = len(index_payload)
    return {
        "evidence_total": total,
        "evidence_locked_total": locked,
        "evidence_unlocked_total": total - locked,
    }


def _extract_notice_evidence_ids(notice: Dict[str, Any]) -> List[str]:
    evidence = notice.get("evidence_package") or {}
    return evidence_engine.extract_evidence_ids(evidence)


def _list_notice_ids(notices_dir: Path) -> List[str]:
    if not notices_dir.exists():
        return []
    ids = set()
    for path in notices_dir.glob("*.json"):
        notice_id = path.stem.split("__")[0]
        if notice_id:
            ids.add(notice_id)
    return sorted(ids)


def _list_job_ids(transmissions_dir: Path) -> List[str]:
    if not transmissions_dir.exists():
        return []
    ids = set()
    for path in transmissions_dir.glob("*.json"):
        job_id = path.stem.split("__")[0]
        if job_id:
            ids.add(job_id)
    return sorted(ids)


def _list_counter_ids(counter_dir: Path) -> List[str]:
    if not counter_dir.exists():
        return []
    ids = set()
    for path in counter_dir.glob("*.json"):
        counter_id = path.stem.split("__")[0]
        if counter_id:
            ids.add(counter_id)
    return sorted(ids)


def _payload_hash(payload: Any) -> Optional[str]:
    if payload is None:
        return None
    try:
        payload_bytes = json.dumps(
            payload, sort_keys=True, ensure_ascii=True
        ).encode("utf-8")
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(payload_bytes).hexdigest()


def _extract_notice_id(event: Dict[str, Any]) -> Optional[str]:
    for key in ("after", "before", "meta"):
        payload = event.get(key)
        if isinstance(payload, dict):
            if payload.get("notice_id"):
                return str(payload.get("notice_id"))
            if payload.get("original_notice_id"):
                return str(payload.get("original_notice_id"))
    return None


def _build_notice_timeline(notice_id: str, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for event in events:
        action = event.get("action")
        if action not in NOTICE_ACTION_STATES:
            continue
        if _extract_notice_id(event) != notice_id:
            continue
        timestamp = event.get("timestamp")
        if not timestamp:
            continue
        entries.append(
            {
                "timestamp": timestamp,
                "state": NOTICE_ACTION_STATES[action],
                "action": action,
                "actor_id": event.get("actor_id"),
            }
        )
    entries.sort(
        key=lambda item: (
            _parse_iso8601(str(item.get("timestamp") or "")) or datetime.max,
            item.get("action") or "",
        )
    )
    return entries


def _collect_actors(
    notices: List[Dict[str, Any]],
    transmissions: List[Dict[str, Any]],
    counters: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
) -> List[str]:
    actors = set()
    for event in events:
        if event.get("actor_id"):
            actors.add(str(event.get("actor_id")))
    for notice in notices:
        if notice.get("approved_by"):
            actors.add(str(notice.get("approved_by")))
        signature = notice.get("signature") or {}
        if signature.get("signed_by"):
            actors.add(str(signature.get("signed_by")))
    for job in transmissions:
        if job.get("created_by"):
            actors.add(str(job.get("created_by")))
    for counter in counters:
        for field in ("created_by", "updated_by"):
            if counter.get(field):
                actors.add(str(counter.get(field)))
        signature = counter.get("signature") or {}
        if signature.get("signed_by"):
            actors.add(str(signature.get("signed_by")))
    return sorted(actors)


def _filter_events_for_notices(
    notice_ids: List[str], events: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    if not notice_ids:
        return []
    notice_id_set = set(notice_ids)
    scoped: List[Dict[str, Any]] = []
    for event in events:
        notice_id = _extract_notice_id(event)
        if notice_id and notice_id in notice_id_set:
            scoped.append(event)
    scoped.sort(
        key=lambda item: (
            _parse_iso8601(str(item.get("timestamp") or "")) or datetime.max,
            item.get("action") or "",
            item.get("actor_id") or "",
        )
    )
    return scoped


def generate_defense_pack(
    target_id: str, target_type: str = "notice", format: str = "json"
) -> Dict[str, Any] | str:
    if target_type not in {"notice", "matter"}:
        raise ValueError("target_type must be notice or matter.")
    if format not in {"json", "text"}:
        raise ValueError("format must be json or text.")

    warnings: List[str] = []
    data_dir = _data_dir()

    notice_ids: List[str] = []
    if target_type == "notice":
        notice = notice_store.load_notice(target_id)
        notice_ids = [str(notice.get("notice_id") or target_id)]
    else:
        notices_dir = data_dir / "notices"
        for notice_id in _list_notice_ids(notices_dir):
            payload = None
            draft_path = notices_dir / f"{notice_id}.json"
            official_path = notices_dir / f"{notice_id}__official.json"
            if draft_path.exists():
                payload = _load_json(draft_path, warnings)
            if payload is None and official_path.exists():
                payload = _load_json(official_path, warnings)
            if payload is None:
                continue
            if str(payload.get("matter_id") or "") == target_id:
                notice_ids.append(notice_id)
        if not notice_ids:
            raise ValueError("No notices found for matter.")

    notices: List[Dict[str, Any]] = []
    for notice_id in sorted(set(notice_ids)):
        notices.append(notice_store.load_notice(notice_id))

    transmissions: List[Dict[str, Any]] = []
    transmissions_dir = data_dir / "transmissions"
    for job_id in _list_job_ids(transmissions_dir):
        job = transmission_store.load_job(job_id)
        if str(job.get("notice_id") or "") in notice_ids:
            payload_hash = _payload_hash((job.get("send_plan") or {}).get("payload"))
            job_entry = dict(job)
            if payload_hash:
                job_entry["payload_hash"] = payload_hash
            transmissions.append(job_entry)

    counter_notices: List[Dict[str, Any]] = []
    counter_dir = data_dir / "counter_notices"
    for counter_id in _list_counter_ids(counter_dir):
        counter = counter_notice_store.load_counter_notice(counter_id)
        if str(counter.get("original_notice_id") or "") in notice_ids:
            counter_notices.append(counter)

    audit_events = _load_jsonl(_audit_log_path(), warnings)
    scoped_events = _filter_events_for_notices(notice_ids, audit_events)

    timeline: List[Dict[str, Any]] = []
    for notice_id in notice_ids:
        timeline.extend(_build_notice_timeline(notice_id, scoped_events))

    actors = _collect_actors(notices, transmissions, counter_notices, scoped_events)

    evidence_index = _load_evidence_index(data_dir, warnings)
    evidence_summary = _summarize_evidence(evidence_index)
    evidence_ids: List[str] = []
    for notice in notices:
        if notice.get("state") != "sent":
            continue
        evidence_ids.extend(_extract_notice_evidence_ids(notice))
    evidence_ids = sorted(set(evidence_ids))

    pack = DefensePack(
        target_id=target_id,
        target_type=target_type,
        generated_at=_now_iso(),
        notices=sorted(notices, key=lambda item: item.get("notice_id", "")),
        transmissions=sorted(transmissions, key=lambda item: item.get("job_id", "")),
        counter_notices=sorted(
            counter_notices, key=lambda item: item.get("counter_notice_id", "")
        ),
        timeline=timeline,
        actors=actors,
        warnings=warnings,
        evidence_summary=evidence_summary,
        evidence_ids=evidence_ids,
    )

    payload = {
        "target_id": pack.target_id,
        "target_type": pack.target_type,
        "generated_at": pack.generated_at,
        "notices": pack.notices,
        "transmissions": pack.transmissions,
        "counter_notices": pack.counter_notices,
        "timeline": pack.timeline,
        "actors": pack.actors,
        "warnings": pack.warnings,
        "evidence_summary": pack.evidence_summary,
        "evidence_ids": pack.evidence_ids,
    }

    if format == "json":
        return payload

    lines: List[str] = [
        "Audit Defense Pack",
        f"Target: {pack.target_type} {pack.target_id}",
        f"Generated At: {pack.generated_at}",
        "",
        "Notices:",
    ]
    for notice in pack.notices:
        lines.append(f"- {notice.get('notice_id')} ({notice.get('state')})")
    lines.append("")
    lines.append("Transmissions:")
    for job in pack.transmissions:
        lines.append(
            f"- {job.get('job_id')} notice={job.get('notice_id')} state={job.get('state')}"
        )
    lines.append("")
    lines.append("Counter Notices:")
    for counter in pack.counter_notices:
        lines.append(
            f"- {counter.get('counter_notice_id')} state={counter.get('state')}"
        )
    lines.append("")
    lines.append("Timeline:")
    for entry in pack.timeline:
        lines.append(
            f"- {entry.get('timestamp')} {entry.get('state')} ({entry.get('action')})"
        )
    lines.append("")
    lines.append("Actors:")
    for actor in pack.actors:
        lines.append(f"- {actor}")
    if pack.warnings:
        lines.append("")
        lines.append("Warnings:")
        for warning in pack.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)
