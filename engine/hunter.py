"""Automated Hunter: SerpAPI-backed advisory-only search runs."""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from engine import search_playbooks, search_store
from engine.search_provider import SerpApiProvider


ADVISORY_DISCLAIMER = search_store.ADVISORY_DISCLAIMER

UGC_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
    "reddit.com",
    "twitch.tv",
    "soundcloud.com",
    "vimeo.com",
}

REVIEW_KEYWORDS = {"review", "reaction", "commentary", "analysis", "news", "critic"}
TRANSFORM_KEYWORDS = {"parody", "remix", "cover", "transformative", "commentary"}

_KEYWORD_TAGS: List[Tuple[str, str]] = [
    ("download", "download"),
    ("mp3", "mp3"),
    ("zip", "zip"),
    ("torrent", "torrent"),
    ("crack", "crack"),
    ("keygen", "keygen"),
    ("serial", "serial"),
    ("leak", "leak"),
]


def run_hunter(
    data_dir: Path,
    client_id: str,
    created_by: str,
    matter_id: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    env = env or os.environ
    provider_info = resolve_provider(env)
    provider = provider_info["provider"]
    api_key = provider_info["api_key"]
    if provider != "serpapi" or not api_key:
        return _failed_report(
            client_id=client_id,
            created_by=created_by,
            provider=provider,
            errors=[provider_info.get("reason") or "Search provider disabled."],
        )

    rights_dir = search_store.get_rights_dir(data_dir)
    clients = _load_json(rights_dir / "clients.json", [])
    works = _load_json(rights_dir / "works.json", [])
    client_record = next(
        (record for record in clients if str(record.get("client_id") or "") == client_id),
        {},
    )
    client_name = str(client_record.get("name") or client_id)
    client_works = [
        work
        for work in works
        if str(work.get("client_id") or "") == client_id
        and (not matter_id or str(work.get("matter_id") or "") == matter_id)
    ]

    max_queries = _env_int(env, "SEARCH_MAX_QUERIES", 12)
    query_pack, query_map = build_query_pack(client_works, client_name, max_queries)
    if not query_pack:
        return _failed_report(
            client_id=client_id,
            created_by=created_by,
            provider=provider,
            errors=["No queries built from client works."],
            data_dir=data_dir,
        )

    region = (env.get("SEARCH_REGION") or "us").strip()
    safe = (env.get("SEARCH_SAFE") or "active").strip()
    max_results = _env_int(env, "SEARCH_MAX_RESULTS_PER_QUERY", 10)
    rpm = max(1, _env_int(env, "SEARCH_RATE_LIMIT_RPM", 30))

    run_id = str(uuid.uuid4())
    created_at = _now_iso()
    errors: List[str] = []
    candidates: List[Dict[str, Any]] = []
    total_results = 0

    provider_client = SerpApiProvider(api_key=api_key)
    interval = 60.0 / float(rpm)

    for idx, query in enumerate(query_pack):
        if idx > 0:
            time.sleep(interval)
        results = provider_client.search(query, region=region, safe=safe, num=max_results)
        if provider_client.last_error:
            errors.append(f"query_error:{query}:{provider_client.last_error}")
        snapshot_payload = provider_client.last_payload
        if snapshot_payload is not None:
            snapshot_record = _build_snapshot(
                run_id,
                snapshot_payload,
                query,
                provider=provider,
                region=region,
                safe=safe,
                num=max_results,
            )
            search_store.append_jsonl(_search_snapshots_path(rights_dir), snapshot_record)
        else:
            errors.append(f"missing_payload:{query}")
        normalized = normalize_results(results)
        total_results += len(normalized)
        for item in normalized:
            url = item.get("url", "")
            title = item.get("title", "")
            snippet = item.get("snippet", "")
            score, tags = score_result(url, title, snippet)
            risk = assess_candidate_risk(url, title, snippet)
            candidates.append(
                {
                    "finding_id": str(uuid.uuid4()),
                    "run_id": run_id,
                    "client_id": client_id,
                    "work_id": query_map.get(query),
                    "url": url,
                    "title": title,
                    "snippet": snippet,
                    "rank": item.get("position", 0),
                    "matched_query": query,
                    "score": score,
                    "tags": tags,
                    "risk_level": risk["risk_level"],
                    "risk_flags": risk["flags"],
                    "status": "candidate",
                    "created_at": created_at,
                }
            )

    deduped_candidates = dedupe_candidates(candidates)
    for candidate in deduped_candidates:
        search_store.append_jsonl(_finding_candidates_path(rights_dir), candidate)

    status = "completed" if not errors else "completed_with_errors"
    run_record = {
        "run_id": run_id,
        "org_id": _org_id_from_env(env),
        "client_id": client_id,
        "matter_id": matter_id,
        "created_at": created_at,
        "created_by": created_by,
        "provider": provider,
        "region": region,
        "safe": safe,
        "query_pack": list(query_pack),
        "status": status,
        "stats": {
            "queries": len(query_pack),
            "results": total_results,
            "candidates": len(deduped_candidates),
        },
        "errors": errors,
        "advisory_disclaimer": ADVISORY_DISCLAIMER,
        "locked_at": None,
    }
    search_store.append_jsonl(_search_runs_path(rights_dir), run_record)

    report = {
        "run_id": run_id,
        "created_at": created_at,
        "provider": provider,
        "region": region,
        "safe": safe,
        "query_count": len(query_pack),
        "result_count": total_results,
        "candidate_count": len(deduped_candidates),
        "top_domains": top_domains(deduped_candidates),
        "disclaimer": ADVISORY_DISCLAIMER,
        "status": status,
        "errors": errors,
    }
    return {"run": run_record, "report": report, "candidates": deduped_candidates}


def build_query_pack(
    works: List[Dict[str, Any]],
    client_name: str,
    max_queries: int,
) -> Tuple[List[str], Dict[str, Optional[str]]]:
    queries: List[str] = []
    query_map: Dict[str, Optional[str]] = {}
    seen = set()
    for work in works:
        work_id = str(work.get("work_id") or "") or None
        for query in search_playbooks.build_queries(work, client_name, max_queries):
            if len(queries) >= max_queries:
                break
            key = query.lower()
            if key in seen:
                continue
            seen.add(key)
            queries.append(query)
            query_map[query] = work_id
        if len(queries) >= max_queries:
            break
    return queries, query_map


def normalize_results(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(results, start=1):
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        title = str(item.get("title") or url).strip()
        snippet = str(item.get("snippet") or "").strip()
        position = item.get("position", idx)
        try:
            rank = int(position)
        except Exception:
            rank = idx
        normalized.append(
            {
                "url": url,
                "title": title,
                "snippet": snippet,
                "position": rank,
            }
        )
    return normalized


def resolve_provider(env: Dict[str, str]) -> Dict[str, Any]:
    _ensure_search_defaults(env)
    provider = (env.get("SEARCH_PROVIDER") or "none").strip().lower()
    if not provider or provider == "none":
        return {
            "provider": "none",
            "enabled": False,
            "reason": "Search provider disabled.",
            "warning": "provider disabled",
            "api_key": "",
        }
    if provider != "serpapi":
        return {
            "provider": "none",
            "enabled": False,
            "reason": f"Unknown SEARCH_PROVIDER: {provider}.",
            "warning": "unknown provider",
            "api_key": "",
        }
    api_key = (env.get("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        return {
            "provider": "none",
            "enabled": False,
            "reason": "Missing SERPAPI_API_KEY.",
            "warning": "missing key",
            "api_key": "",
        }
    return {
        "provider": "serpapi",
        "enabled": True,
        "reason": "",
        "warning": "",
        "api_key": api_key,
    }


def score_result(url: str, title: str, snippet: str) -> Tuple[int, List[str]]:
    haystack = f"{url} {title} {snippet}".lower()
    tags: List[str] = []
    for keyword, tag in _KEYWORD_TAGS:
        if keyword in haystack and tag not in tags:
            tags.append(tag)
    return len(tags), tags


def assess_candidate_risk(url: str, title: str, snippet: str) -> Dict[str, Any]:
    haystack = f"{url} {title} {snippet}".lower()
    review_flag = any(token in haystack for token in REVIEW_KEYWORDS)
    transform_flag = any(token in haystack for token in TRANSFORM_KEYWORDS)
    domain = _extract_domain(url).lower()
    ugc_flag = False
    if domain:
        if domain in UGC_DOMAINS or any(domain.endswith(f".{host}") for host in UGC_DOMAINS):
            ugc_flag = True
    flags: List[str] = []
    if review_flag:
        flags.append("review_context")
    if ugc_flag:
        flags.append("ugc_platform")
    if transform_flag:
        flags.append("transformative_hint")
    risk_level = _risk_level(flags)
    return {"risk_level": risk_level, "flags": flags}


def dedupe_candidates(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    deduped: Dict[str, Dict[str, Any]] = {}
    for candidate in candidates:
        url = str(candidate.get("url") or "").strip()
        if not url:
            continue
        key = normalize_url(url)
        if key not in deduped:
            deduped[key] = dict(candidate)
            continue
        existing = deduped[key]
        merged_tags = _merge_tags(existing.get("tags") or [], candidate.get("tags") or [])
        merged_risk_flags = _merge_flags(
            existing.get("risk_flags") or [], candidate.get("risk_flags") or []
        )
        merged_risk_level = _max_risk_level(
            str(existing.get("risk_level") or "low"),
            str(candidate.get("risk_level") or "low"),
        )
        existing_score = int(existing.get("score") or 0)
        incoming_score = int(candidate.get("score") or 0)
        existing_rank = int(existing.get("rank") or 9999)
        incoming_rank = int(candidate.get("rank") or 9999)
        best = existing
        if incoming_score > existing_score or (
            incoming_score == existing_score and incoming_rank < existing_rank
        ):
            best = dict(candidate)
        best["tags"] = merged_tags
        best["score"] = len(merged_tags)
        best["risk_flags"] = merged_risk_flags
        best["risk_level"] = merged_risk_level
        deduped[key] = best
    return list(deduped.values())


def top_domains(candidates: List[Dict[str, Any]], limit: int = 5) -> List[str]:
    counts: Dict[str, int] = {}
    for candidate in candidates:
        host = _extract_domain(str(candidate.get("url") or ""))
        if not host:
            continue
        counts[host] = counts.get(host, 0) + 1
    return [item[0] for item in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower() if parsed.scheme else "http"
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _merge_tags(existing: List[str], incoming: List[str]) -> List[str]:
    merged: List[str] = []
    for _, tag in _KEYWORD_TAGS:
        if tag in existing or tag in incoming:
            merged.append(tag)
    return merged


def _merge_flags(existing: List[str], incoming: List[str]) -> List[str]:
    ordered = ["review_context", "ugc_platform", "transformative_hint"]
    merged: List[str] = []
    for flag in ordered:
        if flag in existing or flag in incoming:
            merged.append(flag)
    for flag in existing + incoming:
        if flag not in merged:
            merged.append(flag)
    return merged


def _risk_level(flags: List[str]) -> str:
    if not flags:
        return "low"
    if len(flags) >= 2 or "transformative_hint" in flags:
        return "high"
    return "medium"


def _max_risk_level(level_a: str, level_b: str) -> str:
    order = {"low": 0, "medium": 1, "high": 2}
    a_score = order.get(level_a, 0)
    b_score = order.get(level_b, 0)
    return level_a if a_score >= b_score else level_b


def _build_snapshot(
    run_id: str,
    payload: Dict[str, Any],
    query: str,
    *,
    provider: str,
    region: str,
    safe: str,
    num: int,
) -> Dict[str, Any]:
    payload_json = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
    payload_hash = search_store.sha256_json(payload)
    return {
        "run_id": run_id,
        "captured_at": _now_iso(),
        "provider": provider,
        "request_meta": {
            "engine": "google",
            "gl": region,
            "safe": safe,
            "num": num,
            "q": query,
        },
        "provider_payload": payload_json,
        "payload_sha256": payload_hash,
        "query": query,
    }


def _failed_report(
    client_id: str,
    created_by: str,
    provider: str,
    errors: List[str],
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    run_id = str(uuid.uuid4())
    created_at = _now_iso()
    run_record = {
        "run_id": run_id,
        "org_id": _org_id_from_env(os.environ),
        "client_id": client_id,
        "matter_id": None,
        "created_at": created_at,
        "created_by": created_by,
        "provider": provider,
        "region": "",
        "safe": "",
        "query_pack": [],
        "status": "failed",
        "stats": {"queries": 0, "results": 0, "candidates": 0},
        "errors": errors,
        "advisory_disclaimer": ADVISORY_DISCLAIMER,
    }
    if data_dir is not None:
        rights_dir = search_store.get_rights_dir(data_dir)
        search_store.append_jsonl(_search_runs_path(rights_dir), run_record)
    report = {
        "run_id": run_id,
        "created_at": created_at,
        "provider": provider,
        "region": "",
        "safe": "",
        "query_count": 0,
        "result_count": 0,
        "candidate_count": 0,
        "top_domains": [],
        "disclaimer": ADVISORY_DISCLAIMER,
        "status": "failed",
        "errors": errors,
    }
    return {"run": run_record, "report": report, "candidates": []}


def _org_id_from_env(env: Dict[str, str]) -> str:
    return (
        env.get("UI_ORG_ID")
        or env.get("EXPORT_ORG_ID")
        or env.get("TECHLAW_DEFAULT_ORG")
        or ""
    )


def _env_int(env: Dict[str, str], name: str, default: int) -> int:
    value = (env.get(name) or "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _search_runs_path(rights_dir: Path) -> Path:
    return rights_dir / "search_runs.jsonl"


def _search_snapshots_path(rights_dir: Path) -> Path:
    return rights_dir / "search_snapshots.jsonl"


def _finding_candidates_path(rights_dir: Path) -> Path:
    return rights_dir / "finding_candidates.jsonl"


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _ensure_search_defaults(env: Dict[str, str]) -> None:
    defaults = {
        "SEARCH_MAX_QUERIES": "12",
        "SEARCH_MAX_RESULTS_PER_QUERY": "10",
        "SEARCH_RATE_LIMIT_RPM": "30",
        "SEARCH_REGION": "us",
        "SEARCH_SAFE": "active",
    }
    for key, value in defaults.items():
        if not (env.get(key) or "").strip():
            try:
                env[key] = value
            except Exception:
                continue


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        payload = path.read_text(encoding="utf-8")
    except OSError:
        return default
    if not payload.strip():
        return default
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return default


def _extract_domain(value: str) -> str:
    try:
        parsed = urlparse(value)
    except Exception:
        return ""
    return parsed.hostname or ""
