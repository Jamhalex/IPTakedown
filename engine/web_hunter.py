"""Web hunter intake for manual paste evidence and seeded discovery jobs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import re
import time
import uuid
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from engine import audit_logger, discovery, evidence_engine, rights_registry


_MAX_HTML_BYTES = 256 * 1024
_LINK_RE = re.compile(r'href=["\'](https?://[^"\'>\s]+)["\']', re.IGNORECASE)


@dataclass
class HunterJob:
    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    work_id: str = ""
    client_id: str = ""
    matter_id: str = ""
    actor_id: str = ""
    query_terms: List[str] = field(default_factory=list)
    search_queries: List[str] = field(default_factory=list)
    seed_urls: List[str] = field(default_factory=list)
    domains_allowlist: Optional[List[str]] = None
    max_results: Optional[int] = None
    time_budget_sec: Optional[int] = None
    auto_lock: bool = False
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = None
    status: str = "completed"
    hits_count: int = 0
    deduped_count: int = 0
    warnings: List[str] = field(default_factory=list)
    discovery_ids: List[str] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)


@dataclass
class HunterHit:
    hit_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    job_id: str = ""
    url: str = ""
    domain: str = ""
    discovery_id: str = ""
    evidence_id: str = ""
    seed_url: str = ""
    captured_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    html_path: str = ""


def _current_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _web_hunter_dir(base_dir: str) -> Path:
    path = Path(base_dir) / "web_hunter"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _jobs_path(base_dir: str) -> Path:
    return _web_hunter_dir(base_dir) / "jobs.jsonl"


def _hits_path(base_dir: str) -> Path:
    return _web_hunter_dir(base_dir) / "hits.jsonl"


def _index_path(base_dir: str) -> Path:
    return _web_hunter_dir(base_dir) / "index.json"


def _append_jsonl(path: Path, record: Dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True))
        handle.write("\n")


def _load_jsonl_records(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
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
            if isinstance(payload, dict):
                records.append(payload)
    return records


def _load_index(base_dir: str) -> Dict[str, Dict[str, Any]]:
    path = _index_path(base_dir)
    if not path.exists():
        return {"domains": {}, "urls": {}}
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return {"domains": {}, "urls": {}}
    if not isinstance(payload, dict):
        return {"domains": {}, "urls": {}}
    domains = payload.get("domains")
    urls = payload.get("urls")
    return {
        "domains": domains if isinstance(domains, dict) else {},
        "urls": urls if isinstance(urls, dict) else {},
    }


def _save_index(index: Dict[str, Dict[str, Any]], base_dir: str) -> None:
    path = _index_path(base_dir)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(index, handle, sort_keys=True, ensure_ascii=True, indent=2)


def _normalize_allowlist(domains: Iterable[str]) -> List[str]:
    normalized: List[str] = []
    for value in domains or []:
        candidate = str(value or "").strip()
        if not candidate:
            continue
        try:
            domain = discovery._normalize_domain(candidate)
        except ValueError:
            continue
        if domain not in normalized:
            normalized.append(domain)
    return normalized


def _unique_ordered(values: Iterable[str]) -> List[str]:
    seen: Set[str] = set()
    ordered: List[str] = []
    for value in values:
        candidate = str(value or "").strip()
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        ordered.append(candidate)
    return ordered


def _build_search_queries(work: Dict[str, Any], extra_terms: Iterable[str]) -> List[str]:
    queries: List[str] = []
    title = str(work.get("title") or "").strip()
    if title:
        queries.append(title)
    work_type = str(work.get("type") or "").strip()
    if work_type and work_type not in queries:
        queries.append(work_type)
    identifiers = work.get("identifiers") or []
    for identifier in identifiers:
        if not isinstance(identifier, dict):
            continue
        value = str(identifier.get("value") or "").strip()
        if value and value not in queries:
            queries.append(value)
    for term in extra_terms or []:
        value = str(term or "").strip()
        if value and value not in queries:
            queries.append(value)
    return queries


def _split_seed_url(raw: str) -> Tuple[str, str, Optional[int], str]:
    candidate = str(raw or "").strip()
    if not candidate:
        raise ValueError("seed_url is required.")
    if "://" not in candidate:
        raise ValueError("seed_url must include a scheme.")
    scheme, remainder = candidate.split("://", 1)
    scheme = scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("seed_url must be http or https.")
    host_port = remainder
    path = "/"
    for sep in ("/", "?", "#"):
        idx = remainder.find(sep)
        if idx != -1:
            host_port = remainder[:idx]
            path = remainder[idx:]
            break
    if not path.startswith("/"):
        path = "/" + path
    host = host_port
    port: Optional[int] = None
    if ":" in host_port:
        host_only, port_candidate = host_port.split(":", 1)
        host = host_only
        if port_candidate.isdigit():
            port = int(port_candidate)
    return scheme, host, port, path


def _fetch_seed_html(seed_url: str, timeout: int = 10) -> Tuple[str, str]:
    scheme, host, port, path = _split_seed_url(seed_url)
    port = port or (443 if scheme == "https" else 80)
    connection_cls = HTTPSConnection if scheme == "https" else HTTPConnection
    connection = connection_cls(host, port=port, timeout=timeout)
    try:
        connection.request("GET", path, headers={"User-Agent": "SJLawHunter/1.0"})
        response = connection.getresponse()
        if response.status >= 400:
            raise ValueError(f"seed {seed_url} returned {response.status}")
        payload = response.read()
        text = payload.decode("utf-8", errors="ignore")
        return text, seed_url
    finally:
        connection.close()


def _extract_candidate_urls(html: str) -> List[str]:
    return [match.group(1) for match in _LINK_RE.finditer(html)]


def _capture_html_snapshot(html: str, job_id: str, base_dir: str) -> Path:
    root = evidence_engine.ensure_evidence_dirs(base_dir) / "web_hunter" / job_id
    root.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.html"
    path = root / filename
    snippet = html[:_MAX_HTML_BYTES]
    path.write_text(snippet, encoding="utf-8")
    return path


def _create_discovery_and_evidence(
    normalized_url: str,
    domain: str,
    job_id: str,
    seed_url: str,
    html_text: str,
    actor_id: str,
    client_id: str,
    matter_id: str,
    base_dir: str,
    auto_lock: bool,
) -> Tuple[str, str, str]:
    html_path = _capture_html_snapshot(html_text, job_id, base_dir)
    evidence = evidence_engine.add_evidence_record(
        kind="html_snapshot",
        source_type="web_hunter",
        source_ref=str(html_path),
        actor_id=actor_id,
        client_id=client_id,
        matter_id=matter_id,
        base_dir=base_dir,
    )
    if auto_lock:
        evidence_engine.lock_evidence(
            evidence.evidence_id,
            actor_id=actor_id,
            base_dir=base_dir,
        )
    item = discovery.DiscoveryItem(
        client_id=client_id,
        matter_id=matter_id,
        source="web_hunter",
        url=normalized_url,
        domain=domain,
        discovered_by=actor_id,
        metadata={
            "web_hunter": {
                "job_id": job_id,
                "seed_url": seed_url,
                "evidence_id": evidence.evidence_id,
            }
        },
    )
    record = discovery.add_discovery_item(item, base_dir=base_dir)
    return record.item_id, evidence.evidence_id, str(html_path)


def _record_audit_event(
    actor_id: str,
    action: str,
    after: Dict[str, Any],
    meta: Dict[str, Any],
) -> None:
    audit_logger.append_event(actor_id=actor_id, action=action, before={}, after=after, meta=meta)


def run_hunter_job(
    work_id: str,
    matter_id: str,
    client_id: str,
    actor_id: str,
    seed_urls: Iterable[str],
    query_terms: Iterable[str],
    base_dir: str = "data",
    domains_allowlist: Optional[Iterable[str]] = None,
    max_results: Optional[int] = None,
    time_budget_sec: Optional[int] = None,
    auto_lock_evidence: bool = False,
) -> Dict[str, Any]:
    if not work_id:
        raise ValueError("work_id is required.")
    if not matter_id:
        raise ValueError("matter_id is required.")
    if not client_id:
        raise ValueError("client_id is required.")
    if not actor_id:
        raise ValueError("actor_id is required.")
    seeds = _unique_ordered(seed_urls)
    if not seeds:
        raise ValueError("At least one seed_url is required.")
    if max_results is not None and max_results <= 0:
        raise ValueError("max_results must be a positive integer.")
    if time_budget_sec is not None and time_budget_sec <= 0:
        raise ValueError("time_budget_sec must be a positive integer.")

    if not rights_registry.client_exists(client_id, base_dir=base_dir):
        raise ValueError("client_id not found.")
    if not rights_registry.matter_exists(matter_id, base_dir=base_dir):
        raise ValueError("matter_id not found.")
    work = rights_registry.get_work(work_id, base_dir=base_dir)
    if not work:
        raise ValueError("work_id not found.")
    if work.get("client_id") != client_id:
        raise ValueError("work does not belong to client.")

    job = HunterJob(
        work_id=work_id,
        client_id=client_id,
        matter_id=matter_id,
        actor_id=actor_id,
        query_terms=list(query_terms or []),
        seed_urls=seeds,
        domains_allowlist=_normalize_allowlist(domains_allowlist or []),
        max_results=max_results,
        time_budget_sec=time_budget_sec,
        auto_lock=auto_lock_evidence,
    )
    job.search_queries = _build_search_queries(work, job.query_terms)

    index = _load_index(base_dir)
    seen_hashes: Set[str] = set(index.get("urls", {}).keys())
    _record_audit_event(
        actor_id,
        "HUNTER_JOB_CREATED",
        after={"job_id": job.job_id, "status": "running"},
        meta={
            "client_id": client_id,
            "matter_id": matter_id,
            "work_id": work_id,
            "seed_urls": seeds,
            "query_terms": job.query_terms,
        },
    )

    start_time = time.monotonic()
    for seed in seeds:
        if job.max_results and job.hits_count >= job.max_results:
            job.warnings.append(f"max_results {job.max_results} reached")
            break
        elapsed = time.monotonic() - start_time
        if time_budget_sec and elapsed >= time_budget_sec:
            job.warnings.append(f"time_budget {time_budget_sec}s reached")
            break
        try:
            html_text, source_url = _fetch_seed_html(seed)
        except Exception as exc:
            job.warnings.append(f"{seed} failed: {exc}")
            continue
        candidates = _extract_candidate_urls(html_text)
        for candidate in candidates:
            if job.max_results and job.hits_count >= job.max_results:
                break
            elapsed = time.monotonic() - start_time
            if time_budget_sec and elapsed >= time_budget_sec:
                job.warnings.append(f"time_budget {time_budget_sec}s reached")
                break
            try:
                normalized_url, domain = discovery._normalize_url(candidate)
            except ValueError:
                continue
            domain = str(domain or "")
            allowlist = job.domains_allowlist
            if allowlist and domain not in allowlist:
                continue
            url_hash = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()
            if url_hash in seen_hashes:
                job.deduped_count += 1
                _record_audit_event(
                    actor_id,
                    "HUNTER_DEDUP_SKIPPED",
                    after={"job_id": job.job_id, "url": normalized_url, "domain": domain},
                    meta={"url_hash": url_hash, "seed_url": seed},
                )
                continue
            seen_hashes.add(url_hash)
            discovery_id, evidence_id, html_path = _create_discovery_and_evidence(
                normalized_url,
                domain,
                job.job_id,
                source_url,
                html_text,
                actor_id,
                client_id,
                matter_id,
                base_dir,
                auto_lock_evidence,
            )
            job.discovery_ids.append(discovery_id)
            job.evidence_ids.append(evidence_id)
            job.hits_count += 1
            hit = HunterHit(
                job_id=job.job_id,
                url=normalized_url,
                domain=domain,
                discovery_id=discovery_id,
                evidence_id=evidence_id,
                seed_url=seed,
                html_path=html_path,
            )
            _append_jsonl(_hits_path(base_dir), asdict(hit))
            _record_audit_event(
                actor_id,
                "HUNTER_HIT_RECORDED",
                after={
                    "job_id": job.job_id,
                    "hit_id": hit.hit_id,
                    "url": normalized_url,
                    "domain": domain,
                    "discovery_id": discovery_id,
                    "evidence_id": evidence_id,
                },
                meta={"seed_url": seed},
            )
            index["urls"][url_hash] = {"first_seen": _current_iso(), "job_id": job.job_id, "url": normalized_url}
            if domain:
                index["domains"][domain] = _current_iso()
        else:
            continue
        break

    job.completed_at = _current_iso()
    job.status = "completed"
    job_record = asdict(job)
    _append_jsonl(_jobs_path(base_dir), job_record)
    _save_index(index, base_dir)
    _record_audit_event(
        actor_id,
        "HUNTER_JOB_COMPLETED",
        after={
            "job_id": job.job_id,
            "hits_count": job.hits_count,
            "deduped_count": job.deduped_count,
        },
        meta={
            "warnings": job.warnings,
            "seed_urls": seeds,
            "created_discovery_ids": job.discovery_ids,
            "created_evidence_ids": job.evidence_ids,
        },
    )
    return {
        "job_id": job.job_id,
        "created_discovery_ids": job.discovery_ids,
        "created_evidence_ids": job.evidence_ids,
        "deduped_count": job.deduped_count,
        "hits_count": job.hits_count,
        "warnings": job.warnings,
    }


def list_jobs(base_dir: str = "data", job_id: Optional[str] = None) -> List[Dict[str, Any]]:
    records = _load_jsonl_records(_jobs_path(base_dir))
    if job_id:
        records = [record for record in records if record.get("job_id") == job_id]
    return records


def list_hits(base_dir: str = "data") -> List[Dict[str, Any]]:
    return _load_jsonl_records(_hits_path(base_dir))


def export_job(base_dir: str, job_id: str) -> Dict[str, Any]:
    if not job_id:
        raise ValueError("job_id is required.")
    jobs = list_jobs(base_dir, job_id=job_id)
    if not jobs:
        raise ValueError("job_id not found.")
    hits = [
        record
        for record in _load_jsonl_records(_hits_path(base_dir))
        if record.get("job_id") == job_id
    ]
    return {"job": jobs[-1], "hits": hits}


# ------------------------------------------------------------------
# Manual paste helpers

_STRIP_CHARS = "<>\"'()[]{}.,;:!?"
_URL_RE = re.compile(r"https?://[^\s<>()\"']+", re.IGNORECASE)
_DOMAIN_RE = re.compile(r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?:/[^\s<>()\"']*)?")


def _clean_candidate(value: str) -> str:
    return value.strip(_STRIP_CHARS)


def _normalize_candidate(value: str) -> Optional[str]:
    candidate = _clean_candidate(value)
    if not candidate:
        return None
    try:
        if re.match(r"^https?://", candidate, re.IGNORECASE):
            normalized, _ = discovery._normalize_url(candidate)
            return normalized
        normalized, _ = discovery._normalize_url(f"https://{candidate}")
        return normalized
    except ValueError:
        return None


def extract_urls(text: str) -> List[str]:
    if not text:
        return []
    ranges: List[Tuple[int, int]] = []
    candidates: List[str] = []
    for match in _URL_RE.finditer(text):
        candidates.append(match.group(0))
        ranges.append(match.span())
    for match in _DOMAIN_RE.finditer(text):
        start, end = match.span()
        if any(start >= rng_start and start < rng_end for rng_start, rng_end in ranges):
            continue
        if start > 0 and text[start - 1] == "@":
            continue
        candidates.append(match.group(0))
    seen: Set[str] = set()
    normalized_urls: List[str] = []
    for candidate in candidates:
        normalized = _normalize_candidate(candidate)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        normalized_urls.append(normalized)
    return normalized_urls


def _write_paste_content(pasted_text: str, base_dir: str) -> Path:
    evidence_dir = evidence_engine.ensure_evidence_dirs(base_dir)
    paste_dir = evidence_dir / "manual_paste"
    paste_dir.mkdir(parents=True, exist_ok=True)
    filename = f"web_hunt_{uuid.uuid4().hex}.txt"
    path = paste_dir / filename
    path.write_text(pasted_text, encoding="utf-8")
    return path


def hunt_from_paste(
    query: str,
    pasted_text: str,
    actor_id: str,
    base_dir: str,
) -> Dict[str, object]:
    if not str(query or "").strip():
        raise ValueError("query is required.")
    if not str(pasted_text or "").strip():
        raise ValueError("pasted_text is required.")
    if not str(actor_id or "").strip():
        raise ValueError("actor_id is required.")

    paste_path = _write_paste_content(pasted_text, base_dir)
    record = evidence_engine.add_evidence_record(
        kind="text",
        source_type="manual_paste",
        source_ref=str(paste_path),
        actor_id=actor_id,
        base_dir=base_dir,
    )
    evidence_engine.lock_evidence(record.evidence_id, actor_id=actor_id, base_dir=base_dir)

    urls = extract_urls(pasted_text)
    discovery_item_ids: List[str] = []
    domain_counts: Dict[str, int] = {}
    for url in urls:
        item = discovery.DiscoveryItem(
            source="web_hunt",
            url=url,
            domain=discovery._normalize_url(url)[1],
            discovered_by=actor_id,
            metadata={"web_hunt": {"query": query, "evidence_id": record.evidence_id}},
        )
        created = discovery.add_discovery_item(item, base_dir=base_dir)
        discovery_item_ids.append(created.item_id)
        domain_counts[created.domain] = domain_counts.get(created.domain, 0) + 1

    top_domains = sorted(
        [{"domain": domain, "count": count} for domain, count in domain_counts.items()],
        key=lambda entry: (-entry["count"], entry["domain"]),
    )

    audit_logger.append_event(
        actor_id=actor_id,
        action="WEB_HUNT_CAPTURED",
        before={},
        after={
            "query": query,
            "evidence_id": record.evidence_id,
            "url_count": len(urls),
        },
        meta={
            "query": query,
            "evidence_id": record.evidence_id,
            "url_count": len(urls),
            "top_domains": top_domains,
        },
    )

    return {
        "query": query,
        "evidence_id": record.evidence_id,
        "url_count": len(urls),
        "discovery_item_ids": discovery_item_ids,
        "top_domains": top_domains,
    }
