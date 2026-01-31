import importlib.util
import unittest
from unittest.mock import patch

FLASK_AVAILABLE = importlib.util.find_spec("flask") is not None

if FLASK_AVAILABLE:
    from app.engine_api import app
else:
    app = None  # type: ignore[assignment]


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is required for HTTP API tests")
def test_health_public():
    app.testing = True
    with app.test_client() as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json == {"status": "ok"}


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is required for HTTP API tests")
def test_api_clients_requires_auth():
    app.testing = True
    with app.test_client() as client:
        response = client.get("/api/clients")

    assert response.status_code == 401


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is required for HTTP API tests")
def test_api_clients_with_auth():
    app.testing = True
    sample_rows = [
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "org_id": "org-123",
            "name": "Test Client",
            "created_at": "2024-01-01T00:00:00Z",
        }
    ]

    with patch("app.http_api.fetch_all", return_value=sample_rows):
        with patch(
            "app.auth.api_keys.fetch_one",
            return_value={
                "id": "api-1",
                "org_id": "org-123",
                "actor_id": "actor-123",
                "scope": "read",
                "name": "test-key",
            },
        ):
            with app.test_client() as client:
                response = client.get(
                    "/api/clients", headers={"Authorization": "Bearer secret-key"}
                )

    assert response.status_code == 200
    assert response.json["data"] == sample_rows
    assert response.json["meta"] == {"limit": 200}
