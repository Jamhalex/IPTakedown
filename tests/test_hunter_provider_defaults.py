"""Unit tests for Hunter provider defaults."""

from __future__ import annotations

from engine.hunter import resolve_provider


def test_provider_defaults_to_none():
    info = resolve_provider({})
    assert info["provider"] == "none"
    assert info["enabled"] is False


def test_provider_missing_key_falls_back():
    info = resolve_provider({"SEARCH_PROVIDER": "serpapi"})
    assert info["provider"] == "none"
    assert info["enabled"] is False
    assert "SERPAPI_API_KEY" in info["reason"]


def test_provider_enabled_with_key():
    info = resolve_provider({"SEARCH_PROVIDER": "serpapi", "SERPAPI_API_KEY": "abc"})
    assert info["provider"] == "serpapi"
    assert info["enabled"] is True
