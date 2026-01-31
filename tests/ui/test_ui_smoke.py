"""UI smoke tests covering the Clients flow."""

from __future__ import annotations

import json

import pytest

from ui.app import HAS_FLASK, UIApp

pytestmark = pytest.mark.skipif(
    not HAS_FLASK, reason="Flask is required for UI smoke tests."
)


@pytest.fixture
def ui_client(tmp_path, monkeypatch):
    base_root = tmp_path / "ui-app"
    monkeypatch.setenv("UI_BASE_DIR", str(base_root))
    monkeypatch.setenv("SEARCH_PROVIDER", "none")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    app = UIApp()
    return app._flask_app.test_client(), base_root


@pytest.fixture
def ui_client_with_draft(tmp_path, monkeypatch):
    base_root = tmp_path / "ui-app-draft"
    rights_dir = base_root / "data" / "rights"
    rights_dir.mkdir(parents=True, exist_ok=True)

    clients_path = rights_dir / "clients.json"
    works_path = rights_dir / "works.json"
    clients_path.write_text(
        json.dumps(
            [
                {
                    "client_id": "draft-client",
                    "name": "Draft Client",
                    "status": "draft",
                    "hunt_completed": False,
                    "applicable_law": "US_DMCA",
                    "contact_info": {"email": "draft@example.com"},
                }
            ],
            indent=2,
        ),
        encoding="utf-8",
    )
    works_path.write_text("[]", encoding="utf-8")

    monkeypatch.setenv("UI_BASE_DIR", str(base_root))
    monkeypatch.setenv("SEARCH_PROVIDER", "none")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    app = UIApp()
    return app._flask_app.test_client(), base_root


def test_clients_routes_exist(ui_client):
    client, _ = ui_client

    response = client.get("/")
    assert response.status_code == 200
    assert b"Sistema de Decisiones Legales DMCA" in response.data

    response = client.get("/clients")
    assert response.status_code == 200

    response = client.get("/clients/new")
    assert response.status_code == 200

    response = client.get("/favicon.ico")
    assert response.status_code == 204


def test_clients_activation_gate(ui_client_with_draft):
    client, base_root = ui_client_with_draft

    response = client.get("/clients")
    assert response.status_code == 200
    assert b"Draft Client" in response.data
    assert b"Borrador" in response.data

    redirect_response = client.post(
        "/clients/draft-client/hunt/run",
        data={"prompt": "Launch Web Hunter"},
        follow_redirects=False,
    )
    assert redirect_response.status_code == 302
    assert redirect_response.headers.get("Location") == "/clients"

    clients_path = base_root / "data" / "rights" / "clients.json"
    clients_payload = json.loads(clients_path.read_text(encoding="utf-8"))
    client_record = clients_payload[0]
    assert client_record["status"] == "active"
    assert client_record["hunt_completed"] is True

    list_response = client.get("/clients")
    assert list_response.status_code == 200
    assert b"Draft Client" in list_response.data
    assert b"Activo" in list_response.data


def test_cases_route_still_works(ui_client):
    client, _ = ui_client
    response = client.get("/cases")
    assert response.status_code == 200
