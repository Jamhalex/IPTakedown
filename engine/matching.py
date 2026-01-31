"""Matching engine for discovery candidates and registered works."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid
import logging

from engine import audit_logger, discovery, rights_registry, techlaw


ALLOWED_STATUSES = {"computed", "reviewed", "discarded"}
MODEL_VERSION = "signals_v1"
HIGH_CONFIDENCE_THRESHOLD = 0.8
logger = logging.getLogger(__name__)
DECISION_STATE_MAP = {"reviewed": "accepted", "discarded": "rejected"}

_WEIGHTS = {
    "domain_match": 0.2,
    "url_path_keyword_overlap": 0.2,
    "identifier_hit": 0.3,
    "metadata_title_overlap": 0.2,
    "exact_url_match": 0.4,
}

_EXPLANATION_LABELS = {
    "domain_match": "domain_match",
    "url_path_keyword_overlap": "path_overlap",
    "identifier_hit": "identifier_hit",
    "metadata_title_overlap": "title_overlap",
    "exact_url_match": "exact_url_match",
}


@dataclass
class MatchResult:
    match_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    pair_id: str = ""
    revision: int = 1
    work_id: str = ""
    item_id: str = ""
    client_id: Optional[str] = None
    created_at: str = ""
    model_version: str = MODEL_VERSION
    score: float = 0.0
    signals: Dict[str, Any] = field(default_factory=dict)
    explanation: str = ""
    status: str = "computed"
    reviewer_actor_id: Optional[str] = None
    reviewed_at: Optional[str] = None
    notes: Optional[str] = None


def _matching_dir(base_dir: str) -> Path:
    path = Path(base_dir) / "matching"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _results_path(base_dir: str) -> Path:
    return _matching_dir(base_dir) / "results.jsonl"


def _index_path(base_dir: str) -> Path:
    return _matching_dir(base_dir) / "index.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pair_id(work_id: str, item_id: str) -> str:
    raw = f"{work_id}:{item_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _append_record(record: Dict[str, Any], base_dir: str) -> None:
    path = _results_path(base_dir)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


def _load_index(base_dir: str) -> Optional[Dict[str, Dict[str, Any]]]:
    path = _index_path(base_dir)
    if not path.exists():
        return None
    results_path = _results_path(base_dir)
    if results_path.exists():
        try:
            if path.stat().st_mtime < results_path.stat().st_mtime:
                return None
        except OSError:
            return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return {key: value for key, value in payload.items() if isinstance(value, dict)}


def _load_latest_records(base_dir: str) -> Dict[str, Dict[str, Any]]:
    path = _results_path(base_dir)
    records: Dict[str, Dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            pair_id = payload.get("pair_id")
            if not pair_id:
                continue
            records[str(pair_id)] = payload
    return records


def _tokenize(text: str) -> List[str]:
    if not text:
        return []
    tokens = re.findall(r"[^\W_]+", text.lower())
    return [token for token in tokens if token]


def _split_url_path_query(url: str) -> Tuple[str, str]:
    if "://" not in url:
        return "", ""
    rest = url.split("://", 1)[1]
    rest = rest.split("#", 1)[0]
    cut = len(rest)
    for sep in ("/", "?"):
        idx = rest.find(sep)
        if idx != -1 and idx < cut:
            cut = idx
    suffix = rest[cut:]
    if not suffix:
        return "", ""
    if "?" in suffix:
        path, query = suffix.split("?", 1)
        return path, query
    if suffix.startswith("?"):
        return "", suffix[1:]
    return suffix, ""


def _extract_metadata_text(payload: Any) -> str:
    parts: List[str] = []
    if isinstance(payload, dict):
        for value in payload.values():
            parts.append(_extract_metadata_text(value))
    elif isinstance(payload, list):
        for value in payload:
            parts.append(_extract_metadata_text(value))
    elif isinstance(payload, (str, int, float)):
        parts.append(str(payload))
    return " ".join(part for part in parts if part)


def _try_normalize_domain(value: str) -> Optional[str]:
    try:
        return discovery._normalize_domain(value)
    except Exception:
        return None


def _try_normalize_url(value: str) -> Optional[str]:
    try:
        normalized, _ = discovery._normalize_url(value)
    except Exception:
        return None
    return normalized


def _extract_domains(work: Dict[str, Any]) -> List[str]:
    domains: List[str] = []
    identifiers = work.get("identifiers") or []
    for entry in identifiers:
        if isinstance(entry, dict):
            for key in ("domain", "official_domain", "host"):
                value = entry.get(key)
                if value:
                    normalized = _try_normalize_domain(str(value))
                    if normalized:
                        domains.append(normalized)
            entry_type = entry.get("type") or entry.get("kind")
            value = entry.get("value")
            if entry_type in {"domain", "host", "official_domain"} and value:
                normalized = _try_normalize_domain(str(value))
                if normalized:
                    domains.append(normalized)
            if entry_type in {"official_url", "url"} and value:
                normalized = _try_normalize_domain(str(value))
                if normalized:
                    domains.append(normalized)
            continue
        if isinstance(entry, str):
            normalized = _try_normalize_domain(entry)
            if normalized:
                domains.append(normalized)
    metadata = work.get("metadata") or {}
    for key in ("domain", "official_domain"):
        value = metadata.get(key)
        if value:
            normalized = _try_normalize_domain(str(value))
            if normalized:
                domains.append(normalized)
    for key in ("domains", "official_domains"):
        value = metadata.get(key)
        if isinstance(value, list):
            for item in value:
                normalized = _try_normalize_domain(str(item))
                if normalized:
                    domains.append(normalized)
    for key in ("official_urls", "urls"):
        value = metadata.get(key)
        if isinstance(value, list):
            for item in value:
                normalized = _try_normalize_domain(str(item))
                if normalized:
                    domains.append(normalized)
    return sorted(set(domains))


def _extract_official_urls(work: Dict[str, Any]) -> List[str]:
    urls: List[str] = []
    identifiers = work.get("identifiers") or []
    for entry in identifiers:
        if isinstance(entry, dict):
            for key in ("official_url", "url"):
                value = entry.get(key)
                if value:
                    normalized = _try_normalize_url(str(value))
                    if normalized:
                        urls.append(normalized)
            entry_type = entry.get("type") or entry.get("kind")
            value = entry.get("value")
            if entry_type in {"official_url", "url"} and value:
                normalized = _try_normalize_url(str(value))
                if normalized:
                    urls.append(normalized)
            continue
        if isinstance(entry, str) and "://" in entry:
            normalized = _try_normalize_url(entry)
            if normalized:
                urls.append(normalized)
    metadata = work.get("metadata") or {}
    value = metadata.get("official_urls")
    if isinstance(value, list):
        for item in value:
            normalized = _try_normalize_url(str(item))
            if normalized:
                urls.append(normalized)
    return sorted(set(urls))


def _extract_identifiers(work: Dict[str, Any]) -> List[str]:
    identifiers: List[str] = []
    entries = work.get("identifiers") or []
    for entry in entries:
        if isinstance(entry, dict):
            for key, value in entry.items():
                if value in (None, ""):
                    continue
                if key in {"url", "official_url", "domain", "official_domain", "host"}:
                    continue
                if key in {"type", "kind"}:
                    continue
                identifiers.append(str(value))
            continue
        if isinstance(entry, str):
            if "://" in entry or "/" in entry:
                continue
            identifiers.append(entry)
    return [identifier for identifier in identifiers if identifier]


def _compute_signals(
    work: Dict[str, Any],
    item: Dict[str, Any],
    normalized_url: str,
    item_domain: str,
) -> Tuple[float, Dict[str, Any], str]:
    numeric_signals: Dict[str, float] = {}
    warnings: List[str] = []

    work_title = str(work.get("title") or "")
    title_tokens = _tokenize(work_title)
    path, query = _split_url_path_query(normalized_url)
    url_tokens = _tokenize(f"{path} {query}")

    domains = _extract_domains(work)
    if domains:
        numeric_signals["domain_match"] = 1.0 if item_domain in domains else 0.0

    if title_tokens and url_tokens:
        overlap = set(title_tokens) & set(url_tokens)
        numeric_signals["url_path_keyword_overlap"] = round(
            len(overlap) / len(set(title_tokens)), 4
        )

    identifiers = _extract_identifiers(work)
    if identifiers:
        haystack = f"{normalized_url} {_extract_metadata_text(item.get('metadata') or {})}".lower()
        hit = any(identifier.lower() in haystack for identifier in identifiers)
        numeric_signals["identifier_hit"] = 1.0 if hit else 0.0

    metadata = item.get("metadata") or {}
    metadata_title = ""
    for key in ("title", "name"):
        value = metadata.get(key)
        if value:
            metadata_title = f"{metadata_title} {value}".strip()
    if metadata_title and title_tokens:
        meta_tokens = _tokenize(metadata_title)
        if meta_tokens:
            overlap = set(title_tokens) & set(meta_tokens)
            numeric_signals["metadata_title_overlap"] = round(
                len(overlap) / len(set(title_tokens)), 4
            )

    official_urls = _extract_official_urls(work)
    if official_urls:
        numeric_signals["exact_url_match"] = 1.0 if normalized_url in official_urls else 0.0

    work_client_id = work.get("client_id")
    item_client_id = item.get("client_id")
    if item_client_id and work_client_id and item_client_id != work_client_id:
        warnings.append("client_id_mismatch")

    available_signals = list(numeric_signals.keys())
    score = 0.0
    if available_signals:
        total_weight = sum(_WEIGHTS.get(name, 0.0) for name in available_signals)
        if total_weight > 0:
            weighted = sum(
                numeric_signals[name] * _WEIGHTS.get(name, 0.0)
                for name in available_signals
            )
            score = weighted / total_weight
    score = max(0.0, min(1.0, round(score, 6)))

    contributions = [
        (name, numeric_signals.get(name, 0.0) * _WEIGHTS.get(name, 0.0))
        for name in available_signals
    ]
    contributions.sort(key=lambda entry: entry[1], reverse=True)
    top_signals = [
        _EXPLANATION_LABELS.get(name, name)
        for name, value in contributions
        if value > 0
    ]
    top_signals = top_signals[:2]

    if not available_signals:
        explanation = "Score 0.00: insufficient signals."
    else:
        if top_signals:
            explanation = f"Score {score:.2f}: " + " + ".join(top_signals)
        else:
            explanation = f"Score {score:.2f}: signals present but no overlap"

    if not domains:
        explanation = f"{explanation}; domain unknown"
    if warnings:
        explanation = f"{explanation}; warnings: {', '.join(warnings)}"

    signals: Dict[str, Any] = dict(numeric_signals)
    signals["available_signals"] = available_signals
    if warnings:
        signals["warnings"] = warnings
    return score, signals, explanation


def compute_match(
    work_id: str,
    item_id: str,
    base_dir: str = "data",
    actor_id: str = "system",
) -> MatchResult:
    if not str(work_id or "").strip():
        raise ValueError("work_id is required.")
    if not str(item_id or "").strip():
        raise ValueError("item_id is required.")
    work = rights_registry.get_work(work_id, base_dir=base_dir)
    if not work:
        raise ValueError("work_id not found.")
    client_id = work.get("client_id")
    if client_id and not rights_registry.client_exists(client_id, base_dir=base_dir):
        raise ValueError("client_id not found.")
    item = discovery.get_discovery_item(item_id, base_dir=base_dir)
    if not item:
        raise ValueError("item_id not found.")
    url = str(item.get("url") or "").strip()
    if not url:
        raise ValueError("discovery url is required.")

    normalized_url, domain = discovery._normalize_url(url)
    item_domain = str(item.get("domain") or domain).lower()

    score, signals, explanation = _compute_signals(work, item, normalized_url, item_domain)

    pair_id = _pair_id(work_id, item_id)
    latest = _load_index(base_dir) or _load_latest_records(base_dir)
    previous = latest.get(pair_id)
    revision = 1
    if previous and isinstance(previous.get("revision"), int):
        revision = int(previous["revision"]) + 1

    record = MatchResult(
        match_id=str(uuid.uuid4()),
        pair_id=pair_id,
        revision=revision,
        work_id=work_id,
        item_id=item_id,
        client_id=client_id,
        created_at=_now_iso(),
        model_version=MODEL_VERSION,
        score=score,
        signals=signals,
        explanation=explanation,
        status="computed",
    )

    _append_record(asdict(record), base_dir)

    audit_logger.append_event(
        actor_id=actor_id,
        action="MATCH_COMPUTED",
        before={},
        after={"pair_id": pair_id, "revision": revision},
        meta={
            "pair_id": pair_id,
            "work_id": work_id,
            "item_id": item_id,
            "score": score,
            "model_version": MODEL_VERSION,
        },
    )

    context = techlaw.build_context(actor_id=actor_id)
    detection_event_id = item.get("detection_event_id")
    if context and detection_event_id:
        try:
            techlaw.create_match(
                context,
                detection_event_id=detection_event_id,
                work_id=work_id,
                pair_id=pair_id,
                confidence=score,
                method=MODEL_VERSION,
                rationale=explanation,
            )
        except techlaw.TechLawError as exc:
            logger.debug("techlaw match normalization skipped: %s", exc)
    elif context:
        logger.debug("techlaw context present but detection_event_id missing for item %s", item_id)
    return record


def list_matches(
    min_score: Optional[float] = None,
    status: Optional[str] = None,
    client_id: Optional[str] = None,
    limit: Optional[int] = None,
    base_dir: str = "data",
) -> List[MatchResult]:
    if status and status not in ALLOWED_STATUSES:
        raise ValueError("status is invalid.")
    if min_score is not None:
        if not isinstance(min_score, (float, int)):
            raise ValueError("min_score must be numeric.")
        if min_score < 0 or min_score > 1:
            raise ValueError("min_score must be between 0 and 1.")
    if limit is not None and (not isinstance(limit, int) or limit <= 0):
        raise ValueError("limit must be a positive integer.")

    records = _load_index(base_dir) or _load_latest_records(base_dir)
    results: List[MatchResult] = []
    for record in records.values():
        score = record.get("score")
        if min_score is not None and isinstance(score, (int, float)):
            if float(score) < float(min_score):
                continue
        if status and record.get("status") != status:
            continue
        if client_id and record.get("client_id") != client_id:
            continue
        results.append(MatchResult(**record))

    results.sort(key=lambda entry: (entry.created_at or "", entry.pair_id or ""))
    if limit is not None:
        return results[:limit]
    return results


def mark_match_status(
    pair_id: str,
    new_status: str,
    actor_id: str,
    reason: Optional[str] = None,
    base_dir: str = "data",
) -> MatchResult:
    if not str(pair_id or "").strip():
        raise ValueError("pair_id is required.")
    if new_status not in ALLOWED_STATUSES:
        raise ValueError("status is invalid.")
    if not str(actor_id or "").strip():
        raise ValueError("actor_id is required.")

    latest = _load_latest_records(base_dir)
    current = latest.get(pair_id)
    if not current:
        raise ValueError("pair_id not found.")

    from_status = current.get("status")
    revision = 1
    if isinstance(current.get("revision"), int):
        revision = int(current["revision"]) + 1

    updated = dict(current)
    updated["match_id"] = str(uuid.uuid4())
    updated["revision"] = revision
    updated["status"] = new_status
    updated["reviewed_at"] = _now_iso()
    updated["reviewer_actor_id"] = actor_id
    if reason:
        updated["notes"] = reason

    _append_record(updated, base_dir)

    audit_logger.append_event(
        actor_id=actor_id,
        action="MATCH_STATUS_CHANGED",
        before={"pair_id": pair_id, "status": from_status},
        after={"pair_id": pair_id, "status": new_status},
        meta={
            "pair_id": pair_id,
            "from_status": from_status,
            "to_status": new_status,
            "actor_id": actor_id,
            "reason": reason,
        },
    )

    context = techlaw.build_context(actor_id=actor_id)
    decision_state = DECISION_STATE_MAP.get(new_status)
    if context and decision_state:
        try:
            techlaw.record_match_decision(
                context,
                pair_id=pair_id,
                decision_state=decision_state,
                rationale=reason,
            )
        except techlaw.TechLawError as exc:
            logger.debug("techlaw decision log skipped: %s", exc)
    return MatchResult(**updated)


def rebuild_match_index(base_dir: str = "data") -> Dict[str, Any]:
    records = _load_latest_records(base_dir)
    path = _index_path(base_dir)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(records, handle, sort_keys=True, ensure_ascii=True, indent=2)

    audit_logger.append_event(
        actor_id="system",
        action="MATCH_INDEX_REBUILT",
        before={},
        after={"total_pairs": len(records)},
        meta={"total_pairs": len(records), "output_path": str(path)},
    )
    return {"total_pairs": len(records), "index_path": str(path)}


def get_match_result(pair_id: str, base_dir: str = "data") -> Optional[Dict[str, Any]]:
    if not str(pair_id or "").strip():
        return None
    records = _load_index(base_dir) or _load_latest_records(base_dir)
    record = records.get(pair_id)
    if isinstance(record, dict):
        return record
    return None
