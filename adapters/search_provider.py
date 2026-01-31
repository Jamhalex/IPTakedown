"""Search provider adapters for advisory-only web hunt leads."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    source: str
    rank: int


@dataclass
class SearchResponse:
    provider: str
    query: str
    requested_at: str
    request_id: str
    results: List[SearchResult] = field(default_factory=list)
    raw_hash: str = ""
    message: Optional[str] = None
    raw_payload: Optional[str] = None


@dataclass(frozen=True)
class ProviderStatus:
    provider: str
    label: str
    enabled: bool
    reason: Optional[str] = None


class SearchProvider:
    provider_id = "none"

    def search(self, query: str, *, targets: List[str], context: Dict[str, Any]) -> SearchResponse:
        raise NotImplementedError


class NoneProvider(SearchProvider):
    provider_id = "none"

    def search(self, query: str, *, targets: List[str], context: Dict[str, Any]) -> SearchResponse:
        return SearchResponse(
            provider=self.provider_id,
            query=query,
            requested_at=_now_iso(),
            request_id=str(uuid.uuid4()),
            results=[],
            raw_hash="",
            message="Provider disabled",
        )


class BingProvider(SearchProvider):
    provider_id = "bing"

    def __init__(self, api_key: str, endpoint: str, market: str) -> None:
        self.api_key = api_key
        self.endpoint = endpoint
        self.market = market

    def search(self, query: str, *, targets: List[str], context: Dict[str, Any]) -> SearchResponse:
        request_id = str(uuid.uuid4())
        params = {
            "q": query,
            "mkt": self.market,
            "count": "10",
        }
        headers = {"Ocp-Apim-Subscription-Key": self.api_key}
        data, raw_payload, raw_hash, status = _http_get_json(
            self.endpoint, params=params, headers=headers
        )
        if data is None:
            message = "Provider error" if status else "Provider unavailable"
            return SearchResponse(
                provider=self.provider_id,
                query=query,
                requested_at=_now_iso(),
                request_id=request_id,
                results=[],
                raw_hash=raw_hash,
                message=message,
                raw_payload=raw_payload,
            )

        results: List[SearchResult] = []
        items = ((data.get("webPages") or {}).get("value") or [])
        for idx, item in enumerate(items, start=1):
            url = str(item.get("url") or "")
            if not url:
                continue
            results.append(
                SearchResult(
                    title=str(item.get("name") or url),
                    url=url,
                    snippet=str(item.get("snippet") or ""),
                    source=str(item.get("displayUrl") or ""),
                    rank=idx,
                )
            )

        return SearchResponse(
            provider=self.provider_id,
            query=query,
            requested_at=_now_iso(),
            request_id=request_id,
            results=results,
            raw_hash=raw_hash,
            raw_payload=raw_payload,
        )


class SerpApiProvider(SearchProvider):
    provider_id = "serpapi"

    def __init__(self, api_key: str, endpoint: str) -> None:
        self.api_key = api_key
        self.endpoint = endpoint

    def search(self, query: str, *, targets: List[str], context: Dict[str, Any]) -> SearchResponse:
        request_id = str(uuid.uuid4())
        params = {
            "engine": "google",
            "q": query,
            "api_key": self.api_key,
            "num": "10",
        }
        data, raw_payload, raw_hash, status = _http_get_json(
            self.endpoint, params=params, headers={}
        )
        if data is None:
            message = "Provider error" if status else "Provider unavailable"
            return SearchResponse(
                provider=self.provider_id,
                query=query,
                requested_at=_now_iso(),
                request_id=request_id,
                results=[],
                raw_hash=raw_hash,
                message=message,
                raw_payload=raw_payload,
            )

        results: List[SearchResult] = []
        items = data.get("organic_results") or []
        for idx, item in enumerate(items, start=1):
            url = str(item.get("link") or "")
            if not url:
                continue
            results.append(
                SearchResult(
                    title=str(item.get("title") or url),
                    url=url,
                    snippet=str(item.get("snippet") or ""),
                    source=str(item.get("displayed_link") or ""),
                    rank=int(item.get("position") or idx),
                )
            )

        return SearchResponse(
            provider=self.provider_id,
            query=query,
            requested_at=_now_iso(),
            request_id=request_id,
            results=results,
            raw_hash=raw_hash,
            raw_payload=raw_payload,
        )


def get_search_provider(
    env: Optional[Dict[str, str]] = None,
) -> Tuple[SearchProvider, ProviderStatus]:
    env = env or os.environ
    provider = (env.get("SEARCH_PROVIDER") or "none").strip().lower()
    if provider == "bing":
        api_key = (env.get("BING_API_KEY") or "").strip()
        endpoint = (env.get("BING_ENDPOINT") or "https://api.bing.microsoft.com/v7.0/search").strip()
        market = (env.get("BING_MARKET") or "en-US").strip()
        if not api_key:
            return (
                NoneProvider(),
                ProviderStatus(
                    provider="bing",
                    label="Bing",
                    enabled=False,
                    reason="Missing BING_API_KEY",
                ),
            )
        return (
            BingProvider(api_key=api_key, endpoint=endpoint, market=market),
            ProviderStatus(provider="bing", label="Bing", enabled=True),
        )

    if provider == "serpapi":
        api_key = (env.get("SERPAPI_API_KEY") or "").strip()
        endpoint = "https://serpapi.com/search.json"
        if not api_key:
            return (
                NoneProvider(),
                ProviderStatus(
                    provider="serpapi",
                    label="SerpAPI",
                    enabled=False,
                    reason="Missing SERPAPI_API_KEY",
                ),
            )
        return (
            SerpApiProvider(api_key=api_key, endpoint=endpoint),
            ProviderStatus(provider="serpapi", label="SerpAPI", enabled=True),
        )

    if provider not in {"none", "bing", "serpapi"}:
        return (
            NoneProvider(),
            ProviderStatus(
                provider="none",
                label="Disabled",
                enabled=False,
                reason="Unknown provider",
            ),
        )

    return (
        NoneProvider(),
        ProviderStatus(
            provider="none",
            label="Disabled",
            enabled=False,
            reason="Provider disabled",
        ),
    )


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _http_get_json(
    endpoint: str,
    *,
    params: Dict[str, str],
    headers: Dict[str, str],
    timeout: int = 12,
) -> Tuple[Optional[Dict[str, Any]], str, str, int]:
    host, path, secure = _parse_endpoint(endpoint)
    query = _encode_params(params)
    full_path = path + ("?" + query if query else "")
    raw_payload = ""
    raw_hash = ""
    status = 0
    conn: Optional[http.client.HTTPConnection] = None
    try:
        conn = http.client.HTTPSConnection(host, timeout=timeout) if secure else http.client.HTTPConnection(host, timeout=timeout)
        conn.request("GET", full_path, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        body = resp.read() or b""
        raw_payload = body.decode("utf-8", errors="replace")
        raw_hash = hashlib.sha256(body).hexdigest()
        if status >= 400:
            return None, raw_payload, raw_hash, status
        if not raw_payload:
            return {}, raw_payload, raw_hash, status
        try:
            return json.loads(raw_payload), raw_payload, raw_hash, status
        except json.JSONDecodeError:
            return None, raw_payload, raw_hash, status
    except Exception:
        return None, raw_payload, raw_hash, status
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def _parse_endpoint(endpoint: str) -> Tuple[str, str, bool]:
    trimmed = endpoint.strip()
    secure = True
    if trimmed.startswith("https://"):
        trimmed = trimmed[len("https://") :]
        secure = True
    elif trimmed.startswith("http://"):
        trimmed = trimmed[len("http://") :]
        secure = False
    host, _, path = trimmed.partition("/")
    path = "/" + path if path else "/"
    return host, path, secure


def _encode_params(params: Dict[str, str]) -> str:
    if not params:
        return ""
    parts = []
    for key, value in params.items():
        parts.append(f"{_quote(key)}={_quote(value)}")
    return "&".join(parts)


def _quote(value: str) -> str:
    safe = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    out = []
    for byte in value.encode("utf-8"):
        if byte in safe:
            out.append(chr(byte))
        else:
            out.append("%{:02X}".format(byte))
    return "".join(out)
