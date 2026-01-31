"""Unit tests for candidate risk assessment."""

from __future__ import annotations

from engine.hunter import assess_candidate_risk


def test_assess_candidate_risk_flags():
    risk = assess_candidate_risk(
        "https://youtube.com/watch?v=123",
        "Review and reaction",
        "Parody remix commentary",
    )
    assert "review_context" in risk["flags"]
    assert "ugc_platform" in risk["flags"]
    assert "transformative_hint" in risk["flags"]
    assert risk["risk_level"] == "high"


def test_assess_candidate_risk_low():
    risk = assess_candidate_risk(
        "https://example.com/downloads/file.zip",
        "Direct download",
        "",
    )
    assert risk["risk_level"] == "low"
