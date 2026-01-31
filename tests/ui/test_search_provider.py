"""Unit tests for advisory search provider helpers."""

from __future__ import annotations

import json

from adapters.rate_limit import RateLimiter
from adapters.search_logging import SearchEvent, append_search_event
from adapters.search_provider import NoneProvider, get_search_provider
from ui.app import _is_valid_url


def test_search_provider_default_none(monkeypatch):
    monkeypatch.delenv("SEARCH_PROVIDER", raising=False)
    provider, status = get_search_provider()
    assert isinstance(provider, NoneProvider)
    assert status.provider == "none"
    assert status.enabled is False


def test_search_provider_missing_bing_key(monkeypatch):
    monkeypatch.setenv("SEARCH_PROVIDER", "bing")
    monkeypatch.delenv("BING_API_KEY", raising=False)
    provider, status = get_search_provider()
    assert isinstance(provider, NoneProvider)
    assert status.provider == "bing"
    assert status.enabled is False


def test_rate_limiter_blocks_after_burst():
    limiter = RateLimiter(capacity=2, refill_rate=1.0)
    assert limiter.allow("key", now=0.0) is True
    assert limiter.allow("key", now=0.0) is True
    assert limiter.allow("key", now=0.5) is False
    assert limiter.allow("key", now=1.0) is True


def test_search_event_log_writes(tmp_path):
    event = SearchEvent(
        event_id="event-123",
        org_id="org-1",
        client_id="client-1",
        hunt_id="hunt-1",
        actor="Sergio",
        provider="bing",
        query="test",
        targets=["example.com"],
        timestamp="2026-01-30T00:00:00Z",
        response_summary={"number_of_results": 1, "top_domains": ["example.com"]},
        raw_payload_sha256="abc",
    )
    append_search_event(tmp_path, event, raw_payload=json.dumps({"ok": True}), store_raw_payload=True)
    log_path = tmp_path / "rights" / "search_events.jsonl"
    assert log_path.exists()
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event_id"] == "event-123"
    payload_path = tmp_path / "rights" / "search_payloads" / "event-123.json"
    assert payload_path.exists()


def test_url_validation_blocks_internal_ips():
    assert _is_valid_url("https://example.com") is True
    assert _is_valid_url("http://127.0.0.1/") is False
    assert _is_valid_url("http://10.0.0.1/path") is False
    assert _is_valid_url("http://192.168.1.10") is False
    assert _is_valid_url("http://[::1]/") is False
    assert _is_valid_url("file:///etc/passwd") is False
