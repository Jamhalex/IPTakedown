"""Read-only operations index aggregator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine import matching, web_hunter


@dataclass
class OpsIndex:
    notices: Dict[str, Dict[str, Any]]
    transmissions: Dict[str, Dict[str, Any]]
    send_intents: Dict[str, Dict[str, Any]]
    counter_notices: Dict[str, Dict[str, Any]]
    post_send: Dict[str, List[Dict[str, Any]]]
    audit_events: List[Dict[str, Any]]
    discovery_items: Dict[str, Dict[str, Any]]
    discovery_counts: Dict[str, int]
    discovery_domains: Dict[str, int]
    matching_results: Dict[str, Dict[str, Any]]
    matching_stats: Dict[str, int]
    matching_domains: Dict[str, int]
    evidence_records: Dict[str, Dict[str, Any]]
    evidence_counts: Dict[str, int]
    notice_to_transmissions: Dict[str, List[str]]
    notice_to_sends: Dict[str, List[str]]
    notice_to_counters: Dict[str, List[str]]
    lifecycle: Dict[str, Dict[str, Optional[str]]]
    meta: Dict[str, Any] = field(default_factory=dict)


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


def _normalize_iso8601(value: str) -> Optional[str]:
    parsed = _parse_iso8601(value)
    if parsed is None:
        return None
    return parsed.isoformat()


def _should_normalize(key: str) -> bool:
    return key.endswith("_at") or key in {"timestamp", "created_at", "updated_at"}


def _normalize_timestamps(payload: Any, warnings: List[str], context: str) -> None:
    if isinstance(payload, dict):
        for key, value in list(payload.items()):
            if isinstance(value, (dict, list)):
                _normalize_timestamps(value, warnings, context)
                continue
            if isinstance(value, str) and _should_normalize(key):
                normalized = _normalize_iso8601(value)
                if normalized is None:
                    warnings.append(f"Invalid timestamp at {context}:{key}")
                    continue
                payload[key] = normalized
        return
    if isinstance(payload, list):
        for idx, item in enumerate(payload):
            if isinstance(item, (dict, list)):
                _normalize_timestamps(item, warnings, f"{context}[{idx}]")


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


def _load_notice_records(notices_dir: Path, warnings: List[str]) -> Dict[str, Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    seen_official: Dict[str, bool] = {}
    if not notices_dir.exists():
        return records
    for path in sorted(notices_dir.glob("*.json")):
        payload = _load_json(path, warnings)
        if payload is None:
            continue
        notice_id = payload.get("notice_id") or path.stem.split("__")[0]
        if not notice_id:
            warnings.append(f"Notice missing notice_id at {path}")
            continue
        is_official = "__official" in path.stem
        if notice_id in records and seen_official.get(notice_id, False) and not is_official:
            continue
        records[notice_id] = payload
        seen_official[notice_id] = is_official or seen_official.get(notice_id, False)
        _normalize_timestamps(payload, warnings, f"notice:{notice_id}")
    return records


def _load_transmission_records(
    transmissions_dir: Path, warnings: List[str]
) -> Dict[str, Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    seen_completed: Dict[str, bool] = {}
    if not transmissions_dir.exists():
        return records
    for path in sorted(transmissions_dir.glob("*.json")):
        payload = _load_json(path, warnings)
        if payload is None:
            continue
        job_id = payload.get("job_id") or path.stem.split("__")[0]
        if not job_id:
            warnings.append(f"Transmission missing job_id at {path}")
            continue
        is_completed = "__completed" in path.stem
        if job_id in records and seen_completed.get(job_id, False) and not is_completed:
            continue
        records[job_id] = payload
        seen_completed[job_id] = is_completed or seen_completed.get(job_id, False)
        _normalize_timestamps(payload, warnings, f"transmission:{job_id}")
    return records


def _load_send_intent_records(
    sends_dir: Path, warnings: List[str]
) -> Dict[str, Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    seen_confirmed: Dict[str, bool] = {}
    if not sends_dir.exists():
        return records
    for path in sorted(sends_dir.glob("*.json")):
        payload = _load_json(path, warnings)
        if payload is None:
            continue
        send_id = payload.get("send_id") or path.stem.split("__")[0]
        if not send_id:
            warnings.append(f"Send intent missing send_id at {path}")
            continue
        is_confirmed = "__confirmed" in path.stem
        if send_id in records and seen_confirmed.get(send_id, False) and not is_confirmed:
            continue
        records[str(send_id)] = payload
        seen_confirmed[str(send_id)] = is_confirmed or seen_confirmed.get(str(send_id), False)
        _normalize_timestamps(payload, warnings, f"send:{send_id}")
    return records


def _load_counter_records(
    counter_dir: Path, warnings: List[str]
) -> Dict[str, Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    if not counter_dir.exists():
        return records
    for path in sorted(counter_dir.glob("*.json")):
        payload = _load_json(path, warnings)
        if payload is None:
            continue
        counter_id = payload.get("counter_notice_id") or path.stem.split("__")[0]
        if not counter_id:
            warnings.append(f"Counter notice missing counter_notice_id at {path}")
            continue
        records[counter_id] = payload
        _normalize_timestamps(payload, warnings, f"counter:{counter_id}")
    return records


def _load_post_send_records(
    post_send_dir: Path, warnings: List[str]
) -> Dict[str, List[Dict[str, Any]]]:
    records: Dict[str, List[Dict[str, Any]]] = {}
    if not post_send_dir.exists():
        return records
    for path in sorted(post_send_dir.glob("*.jsonl")):
        notice_id = path.stem
        entries = _load_jsonl(path, warnings)
        for entry in entries:
            _normalize_timestamps(entry, warnings, f"post_send:{notice_id}")
        records[notice_id] = entries
    return records


def _load_discovery_records(
    discovery_dir: Path, warnings: List[str]
) -> Dict[str, Dict[str, Any]]:
    items_path = discovery_dir / "items.jsonl"
    latest: Dict[str, Dict[str, Any]] = {}
    for record in _load_jsonl(items_path, warnings):
        item_id = record.get("item_id")
        if not item_id:
            warnings.append(f"Discovery item missing item_id at {items_path}")
            continue
        latest[str(item_id)] = record
        _normalize_timestamps(record, warnings, f"discovery:{item_id}")
    return latest


def _load_matching_records(
    matching_dir: Path, warnings: List[str]
) -> Dict[str, Dict[str, Any]]:
    results_path = matching_dir / "results.jsonl"
    latest: Dict[str, Dict[str, Any]] = {}
    for record in _load_jsonl(results_path, warnings):
        pair_id = record.get("pair_id")
        if not pair_id:
            warnings.append(f"Match result missing pair_id at {results_path}")
            continue
        latest[str(pair_id)] = record
        _normalize_timestamps(record, warnings, f"match:{pair_id}")
    return latest


def _load_evidence_records(
    evidence_dir: Path, warnings: List[str]
) -> Dict[str, Dict[str, Any]]:
    records_path = evidence_dir / "records.jsonl"
    latest: Dict[str, Dict[str, Any]] = {}
    for record in _load_jsonl(records_path, warnings):
        evidence_id = record.get("evidence_id")
        if not evidence_id:
            warnings.append(f"Evidence record missing evidence_id at {records_path}")
            continue
        latest[str(evidence_id)] = record
        _normalize_timestamps(record, warnings, f"evidence:{evidence_id}")
    return latest


def _extract_notice_id(event: Dict[str, Any]) -> Optional[str]:
    for key in ("after", "before", "meta"):
        payload = event.get(key)
        if isinstance(payload, dict) and payload.get("notice_id"):
            return payload.get("notice_id")
    return None


def _derive_lifecycle(
    notices: Dict[str, Dict[str, Any]], audit_events: List[Dict[str, Any]]
) -> Dict[str, Dict[str, Optional[str]]]:
    lifecycle: Dict[str, Dict[str, Optional[str]]] = {}
    for notice_id in notices.keys():
        lifecycle[notice_id] = {
            "drafted_at": None,
            "approved_at": None,
            "sent_at": None,
            "receipt_attached_at": None,
        }

    action_map = {
        "build_canonical_notice": "drafted_at",
        "NOTICE_APPROVED": "approved_at",
        "NOTICE_SENT": "sent_at",
        "TRANSMISSION_RECEIPT_ATTACHED": "receipt_attached_at",
    }

    for event in audit_events:
        action = event.get("action")
        if action not in action_map:
            continue
        notice_id = _extract_notice_id(event)
        if not notice_id:
            continue
        timestamp = event.get("timestamp")
        if not timestamp:
            continue
        if notice_id not in lifecycle:
            lifecycle[notice_id] = {
                "drafted_at": None,
                "approved_at": None,
                "sent_at": None,
                "receipt_attached_at": None,
            }
        field = action_map[action]
        existing = lifecycle[notice_id].get(field)
        if existing is None:
            lifecycle[notice_id][field] = timestamp
            continue
        existing_dt = _parse_iso8601(str(existing))
        current_dt = _parse_iso8601(str(timestamp))
        if existing_dt and current_dt and current_dt < existing_dt:
            lifecycle[notice_id][field] = timestamp
    return lifecycle


def load_ops_index(base_dir: str = "data") -> OpsIndex:
    base_path = Path(base_dir)
    warnings: List[str] = []

    notices = _load_notice_records(base_path / "notices", warnings)
    transmissions = _load_transmission_records(base_path / "transmissions", warnings)
    send_intents = _load_send_intent_records(base_path / "sends", warnings)
    counter_notices = _load_counter_records(base_path / "counter_notices", warnings)
    post_send = _load_post_send_records(base_path / "post_send", warnings)
    discovery_items = _load_discovery_records(base_path / "discovery", warnings)
    matching_results = _load_matching_records(base_path / "matching", warnings)
    evidence_records = _load_evidence_records(base_path / "evidence", warnings)

    audit_path = base_path / "audit.log"
    audit_events = _load_jsonl(audit_path, warnings)
    for idx, event in enumerate(audit_events):
        _normalize_timestamps(event, warnings, f"audit:{idx}")

    notice_to_transmissions: Dict[str, List[str]] = {}
    for job_id, job in transmissions.items():
        notice_id = job.get("notice_id")
        if not notice_id:
            continue
        notice_to_transmissions.setdefault(str(notice_id), []).append(job_id)

    notice_to_sends: Dict[str, List[str]] = {}
    for send_id, intent in send_intents.items():
        notice_id = intent.get("notice_id")
        if not notice_id:
            continue
        notice_to_sends.setdefault(str(notice_id), []).append(send_id)

    notice_to_counters: Dict[str, List[str]] = {}
    for counter_id, counter in counter_notices.items():
        notice_id = counter.get("original_notice_id")
        if not notice_id:
            continue
        notice_to_counters.setdefault(str(notice_id), []).append(counter_id)

    lifecycle = _derive_lifecycle(notices, audit_events)

    discovery_counts = {
        "total_discovered": len(discovery_items),
        "in_review": 0,
        "discarded": 0,
        "linked": 0,
    }
    discovery_domains: Dict[str, int] = {}
    for record in discovery_items.values():
        status = record.get("status")
        if status in {"in_review", "discarded", "linked"}:
            discovery_counts[status] += 1
        domain = str(record.get("domain") or "").lower()
        if domain:
            discovery_domains[domain] = discovery_domains.get(domain, 0) + 1

    top_domains = sorted(
        (
            {"domain": domain, "count": count}
            for domain, count in discovery_domains.items()
        ),
        key=lambda item: (-item["count"], item["domain"]),
    )

    matching_stats = {
        "total_pairs": len(matching_results),
        "high_confidence_count": 0,
        "low_signal_count": 0,
    }
    matching_domains: Dict[str, int] = {}
    for record in matching_results.values():
        score = record.get("score")
        signals = record.get("signals") or {}
        available = signals.get("available_signals")
        if isinstance(available, list) and not available:
            matching_stats["low_signal_count"] += 1
        if isinstance(score, (int, float)) and float(score) >= matching.HIGH_CONFIDENCE_THRESHOLD:
            matching_stats["high_confidence_count"] += 1
            item_id = record.get("item_id")
            if item_id and item_id in discovery_items:
                domain = str(discovery_items[item_id].get("domain") or "").lower()
                if domain:
                    matching_domains[domain] = matching_domains.get(domain, 0) + 1

    matching_top_domains = sorted(
        (
            {"domain": domain, "count": count}
            for domain, count in matching_domains.items()
        ),
        key=lambda item: (-item["count"], item["domain"]),
    )

    evidence_locked_total = sum(
        1 for record in evidence_records.values() if record.get("locked") is True
    )
    evidence_total = len(evidence_records)
    evidence_counts = {
        "evidence_total": evidence_total,
        "evidence_locked_total": evidence_locked_total,
        "evidence_unlocked_total": evidence_total - evidence_locked_total,
    }
    send_counts = {
        "SEND_QUEUE": sum(
            1 for intent in send_intents.values() if intent.get("status") == "queued"
        ),
        "SENT": sum(
            1 for intent in send_intents.values() if intent.get("status") == "confirmed"
        ),
    }
    hunter_jobs = len(web_hunter.list_jobs(base_dir=str(base_path)))
    hunter_hits = len(web_hunter.list_hits(base_dir=str(base_path)))
    hunter_pending = sum(
        1
        for item in discovery_items.values()
        if str(item.get("source") or "") == "web_hunter"
        and str(item.get("status") or "") == "discovered"
    )

    return OpsIndex(
        notices=notices,
        transmissions=transmissions,
        send_intents=send_intents,
        counter_notices=counter_notices,
        post_send=post_send,
        audit_events=audit_events,
        discovery_items=discovery_items,
        discovery_counts=discovery_counts,
        discovery_domains=discovery_domains,
        matching_results=matching_results,
        matching_stats=matching_stats,
        matching_domains=matching_domains,
        evidence_records=evidence_records,
        evidence_counts=evidence_counts,
        notice_to_transmissions=notice_to_transmissions,
        notice_to_sends=notice_to_sends,
        notice_to_counters=notice_to_counters,
        lifecycle=lifecycle,
        meta={
            "warnings": warnings,
            "discovery_counts": discovery_counts,
            "discovery_top_domains": top_domains,
            "matching_stats": matching_stats,
            "matching_top_domains": matching_top_domains,
            "evidence_counts": evidence_counts,
            "send_counts": send_counts,
            "hunter": {
                "jobs": hunter_jobs,
                "hits": hunter_hits,
                "pending_discovery": hunter_pending,
            },
        },
    )
