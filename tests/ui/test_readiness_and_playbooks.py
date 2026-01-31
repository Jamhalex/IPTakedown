from __future__ import annotations

import json

from ui.app import (
    _build_readiness,
    _generate_suggested_queries,
    _handle_evidence_add,
    _handle_evidence_lock,
)


def test_evidence_append_only(tmp_path, monkeypatch):
    base_root = tmp_path / "ui-evidence"
    rights_dir = base_root / "data" / "rights"
    rights_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = rights_dir / "evidence.json"
    evidence_path.write_text(
        json.dumps(
            [
                {
                    "evidence_id": "ev-1",
                    "capture_type": "url",
                    "source_url": "https://example.com",
                    "state": "unlocked",
                }
            ],
            indent=2,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("UI_BASE_DIR", str(base_root))

    _handle_evidence_add(
        matter_id="",
        case_id="",
        form={"source": "https://example.com/2", "evidence_type": "url", "notes": "note"},
        redirect_path="/",
    )

    evidence_payload = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert len(evidence_payload) == 2
    assert evidence_payload[0]["evidence_id"] == "ev-1"


def test_evidence_lock_preserves_fields(tmp_path, monkeypatch):
    base_root = tmp_path / "ui-lock"
    rights_dir = base_root / "data" / "rights"
    rights_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = rights_dir / "evidence.json"
    evidence_path.write_text(
        json.dumps(
            [
                {
                    "evidence_id": "ev-1",
                    "capture_type": "url",
                    "source_url": "https://example.com",
                    "capture_note": "note",
                    "state": "unlocked",
                }
            ],
            indent=2,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("UI_BASE_DIR", str(base_root))

    _handle_evidence_lock("ev-1", {"redirect": "/"})

    evidence_payload = json.loads(evidence_path.read_text(encoding="utf-8"))
    record = evidence_payload[0]
    assert record["state"] == "locked"
    assert record["locked_at"]
    assert record["locked_by"] == "Sergio"
    assert record["source_url"] == "https://example.com"
    assert record["capture_note"] == "note"


def test_readiness_missing_requirements():
    readiness = _build_readiness(
        scope="matter",
        scope_id="matter-1",
        client_id="client-1",
        matter_exists=True,
        matter_id="matter-1",
        case_id="",
        works=[],
        findings=[],
        evidence=[],
        checklist=None,
    )
    assert readiness["ready"] is False
    assert "At least 1 Work attached" in readiness["missing"]
    assert "At least 1 Finding recorded" in readiness["missing"]
    assert "At least 1 locked Evidence linked to a finding" in readiness["missing"]
    assert "Good-faith checklist completed" in readiness["missing"]


def test_readiness_ready_when_requirements_met():
    checklist = {
        "completed_at": "2026-01-30T00:00:00Z",
        "attestations": [
            {"checked": True},
            {"checked": True},
            {"checked": True},
            {"checked": True},
            {"checked": True},
        ],
    }
    readiness = _build_readiness(
        scope="matter",
        scope_id="matter-1",
        client_id="client-1",
        matter_exists=True,
        matter_id="matter-1",
        case_id="",
        works=[{"client_id": "client-1"}],
        findings=[{"finding_id": "finding-1", "client_id": "client-1", "matter_id": "matter-1"}],
        evidence=[{"finding_id": "finding-1", "state": "locked"}],
        checklist=checklist,
    )
    assert readiness["ready"] is True


def test_playbook_music_queries_include_mp3_and_download():
    queries, _meta, _playbooks, _hints = _generate_suggested_queries(
        "Acme",
        [{"work_id": "w1", "title": "Song X", "type": "music", "client_id": "client-1"}],
        [],
    )
    combined = " ".join(queries).lower()
    assert "mp3" in combined
    assert "download" in combined


def test_playbook_dedup_and_cap():
    works = [
        {"work_id": f"w{i}", "title": f"Title {i}", "type": "software", "client_id": "client-1"}
        for i in range(6)
    ]
    queries, _meta, _playbooks, _hints = _generate_suggested_queries("Client", works, [])
    assert len(queries) <= 12
    lowered = [q.lower() for q in queries]
    assert len(set(lowered)) == len(lowered)


def test_playbook_filename_template_skipped_when_missing():
    queries, _meta, _playbooks, _hints = _generate_suggested_queries(
        "Client",
        [{"work_id": "w1", "title": "Sunset", "type": "image", "client_id": "client-1"}],
        [],
    )
    assert all(query != "\"\"" for query in queries)
