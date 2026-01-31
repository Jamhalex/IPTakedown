"""Assisted search intake helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from engine import audit_logger, discovery


@dataclass
class SearchCandidate:
    url: str
    domain: str
    title: Optional[str] = None
    snippet: Optional[str] = None
    source: str = "manual_paste"


def normalize_candidate(raw: Dict[str, Any]) -> SearchCandidate:
    if not isinstance(raw, dict):
        raise ValueError("Each result must be an object.")
    url = str(raw.get("url") or "").strip()
    if not url:
        raise ValueError("url is required for every result.")
    normalized_url, domain = discovery._normalize_url(url)
    title = raw.get("title")
    snippet = raw.get("snippet")
    source = raw.get("source") or "manual_paste"
    return SearchCandidate(
        url=normalized_url,
        domain=domain,
        title=str(title).strip() if title else None,
        snippet=str(snippet).strip() if snippet else None,
        source=str(source).strip() or "manual_paste",
    )


def import_search_results(
    query: str, results: List[Dict[str, Any]], actor_id: str, base_dir: str
) -> Dict[str, Any]:
    if not str(query or "").strip():
        raise ValueError("query is required.")
    if not isinstance(results, list) or not results:
        raise ValueError("results must be a non-empty list.")
    imported_ids: List[str] = []
    domain_counts: Dict[str, int] = {}
    for raw in results:
        candidate = normalize_candidate(raw)
        metadata = {
            "assisted_search": {
                "query": query,
                "title": candidate.title,
                "snippet": candidate.snippet,
            }
        }
        item = discovery.DiscoveryItem(
            source=candidate.source,
            url=candidate.url,
            domain=candidate.domain,
            metadata=metadata,
            discovered_by=actor_id,
        )
        record = discovery.add_discovery_item(item, base_dir=base_dir)
        imported_ids.append(record.item_id)
        domain_counts[candidate.domain] = domain_counts.get(candidate.domain, 0) + 1
    top_domains = sorted(
        [{"domain": domain, "count": count} for domain, count in domain_counts.items()],
        key=lambda entry: (-entry["count"], entry["domain"]),
    )
    audit_logger.append_event(
        actor_id=actor_id,
        action="ASSISTED_SEARCH_IMPORTED",
        before={},
        after={"query": query, "count": len(imported_ids)},
        meta={
            "query": query,
            "count": len(imported_ids),
            "top_domains": top_domains,
        },
    )
    return {
        "query": query,
        "imported_count": len(imported_ids),
        "discovery_item_ids": imported_ids,
        "top_domains": top_domains,
    }
