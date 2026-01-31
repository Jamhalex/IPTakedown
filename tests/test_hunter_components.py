"""Unit tests for automated hunter helpers."""

from __future__ import annotations

from engine.hunter import dedupe_candidates, normalize_results, score_result
from engine.search_playbooks import build_queries


def test_playbook_music_queries_deterministic():
    work = {"title": "Blue Train", "artist": "John Coltrane", "type": "music"}
    queries = build_queries(work, "Blue Note", max_queries=10)
    assert queries == [
        "\"Blue Train\" \"John Coltrane\" mp3",
        "\"Blue Train\" download",
        "\"John Coltrane\" \"Blue Train\" leak",
        "\"Blue Train\" \"John Coltrane\" filetype:mp3",
    ]


def test_playbook_software_queries_deterministic():
    work = {"title": "Photo Editor Pro", "type": "software"}
    queries = build_queries(work, "Studio Labs", max_queries=10)
    assert queries == [
        "\"Photo Editor Pro\" crack",
        "\"Photo Editor Pro\" serial key",
        "\"Photo Editor Pro\" keygen",
        "\"Photo Editor Pro\" license key",
    ]


def test_normalize_results_filters_and_coerces_rank():
    raw = [
        {"url": "https://example.com/a", "title": "A", "snippet": "x", "position": "2"},
        {"url": "", "title": "B", "snippet": "y", "position": 1},
    ]
    normalized = normalize_results(raw)
    assert len(normalized) == 1
    assert normalized[0]["url"] == "https://example.com/a"
    assert normalized[0]["position"] == 2


def test_score_and_dedupe_candidates():
    score, tags = score_result(
        "https://downloads.example.com/file.mp3",
        "Free Download",
        "",
    )
    assert score == 2
    assert tags == ["download", "mp3"]

    candidates = [
        {
            "url": "https://example.com/item",
            "title": "A",
            "snippet": "",
            "rank": 4,
            "score": 1,
            "tags": ["download"],
        },
        {
            "url": "https://example.com/item",
            "title": "A",
            "snippet": "",
            "rank": 7,
            "score": 2,
            "tags": ["download", "mp3"],
        },
    ]
    deduped = dedupe_candidates(candidates)
    assert len(deduped) == 1
    assert deduped[0]["score"] == 2
    assert deduped[0]["tags"] == ["download", "mp3"]
