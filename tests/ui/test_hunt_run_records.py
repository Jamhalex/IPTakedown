"""UI hunt run records for manual/disabled providers."""

from __future__ import annotations

import json

import pytest

from ui.app import HAS_FLASK, UIApp

pytestmark = pytest.mark.skipif(
    not HAS_FLASK, reason="Flask is required for UI hunt run tests."
)


def _seed_client(base_root, client_id="client-1", status="active"):
    rights_dir = base_root / "data" / "rights"
    rights_dir.mkdir(parents=True, exist_ok=True)
    clients_path = rights_dir / "clients.json"
    works_path = rights_dir / "works.json"
    clients_path.write_text(
        json.dumps(
            [
                {
                    "client_id": client_id,
                    "name": "Client One",
                    "status": status,
                    "hunt_completed": False,
                    "applicable_law": "US_DMCA",
                    "contact_info": {"email": "client@example.com"},
                }
            ],
            indent=2,
        ),
        encoding="utf-8",
    )
    works_path.write_text("[]", encoding="utf-8")


def _load_last_run(base_root):
    runs_path = base_root / "data" / "rights" / "search_runs.jsonl"
    assert runs_path.exists()
    lines = runs_path.read_text(encoding="utf-8").strip().splitlines()
    assert lines
    return json.loads(lines[-1])


def test_hunt_run_creates_manual_record_when_provider_unset(tmp_path, monkeypatch):
    base_root = tmp_path / "ui-app"
    _seed_client(base_root)
    monkeypatch.setenv("UI_BASE_DIR", str(base_root))
    monkeypatch.delenv("SEARCH_PROVIDER", raising=False)
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    app = UIApp()
    client = app._flask_app.test_client()
    client.post(
        "/clients/client-1/hunt/run",
        data={"prompt": "Test prompt"},
        follow_redirects=True,
    )

    record = _load_last_run(base_root)
    assert record["provider"] == "none"
    assert record["status"] == "manual_only"


def test_hunt_run_missing_key_records_manual_and_banner(tmp_path, monkeypatch):
    base_root = tmp_path / "ui-app-missing-key"
    _seed_client(base_root)
    monkeypatch.setenv("UI_BASE_DIR", str(base_root))
    monkeypatch.setenv("SEARCH_PROVIDER", "serpapi")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    app = UIApp()
    client = app._flask_app.test_client()
    response = client.post(
        "/clients/client-1/hunt/run",
        data={"prompt": "Test prompt"},
        follow_redirects=True,
    )

    record = _load_last_run(base_root)
    assert record["provider"] == "none"
    assert record["status"] == "manual_only"
    assert (
        b"Search disabled (SEARCH_PROVIDER=none or missing SERPAPI_API_KEY). Manual-only run recorded."
        in response.data
    )
