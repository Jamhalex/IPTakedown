"""Search provider interface for automated hunter runs."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    import requests
except Exception:  # pragma: no cover - optional dependency guard
    requests = None


class SearchProvider:
    provider_id = "none"

    def __init__(self) -> None:
        self.last_payload: Optional[Dict[str, Any]] = None
        self.last_status: Optional[int] = None
        self.last_error: Optional[str] = None

    def search(self, query: str, region: str, safe: str, num: int) -> List[Dict[str, Any]]:
        raise NotImplementedError


class SerpApiProvider(SearchProvider):
    provider_id = "serpapi"

    def __init__(self, api_key: str, endpoint: str = "https://serpapi.com/search.json") -> None:
        super().__init__()
        self.api_key = api_key
        self.endpoint = endpoint

    def search(self, query: str, region: str, safe: str, num: int) -> List[Dict[str, Any]]:
        self.last_payload = None
        self.last_status = None
        self.last_error = None
        if requests is None:
            self.last_error = "requests not available"
            return []
        params = {
            "engine": "google",
            "q": query,
            "api_key": self.api_key,
            "gl": region,
            "safe": safe,
            "num": str(num),
        }
        try:
            response = requests.get(self.endpoint, params=params, timeout=12)
            self.last_status = response.status_code
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                payload = {}
            self.last_payload = payload
            return normalize_serpapi_results(payload)
        except Exception as exc:
            self.last_error = str(exc)
            return []


def normalize_serpapi_results(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = payload.get("organic_results") or []
    results: List[Dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        url = str(item.get("link") or "").strip()
        if not url:
            continue
        title = str(item.get("title") or url).strip()
        snippet = str(item.get("snippet") or "").strip()
        position = item.get("position")
        try:
            rank = int(position)
        except Exception:
            rank = idx
        results.append(
            {
                "url": url,
                "title": title,
                "snippet": snippet,
                "position": rank,
            }
        )
    return results
