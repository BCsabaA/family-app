"""Unit tests for the v0.3.0 Application Factory and healthcheck endpoint."""
from app import create_app


def test_config():
    """Verify that the application factory loads testing config properly."""
    assert not create_app("development").testing
    assert create_app("testing").testing


def test_healthcheck_endpoint(client):
    """Verify the /health endpoint returns 200 OK and version metadata."""
    response = client.get("/health")
    assert response.status_code == 200

    data = response.get_json()
    assert data["status"] == "ok"
    assert data["app"] == "family-app"
    assert data["version"] == "0.3.0"
    assert data["environment"] == "testing"
