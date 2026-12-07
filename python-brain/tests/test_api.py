"""Tests for the API endpoints."""
import pytest
from fastapi.testclient import TestClient
from tushakula.main import app


@pytest.fixture
def client():
    """Create a test client."""
    return TestClient(app)


def test_root_endpoint(client):
    """Test the root health check."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


def test_health_endpoint(client):
    """Test the detailed health check."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"


def test_turn_endpoint(client):
    """Test the turn evaluation endpoint."""
    response = client.post(
        "/api/turn",
        json={
            "ticket_id": "T1",
            "user_id": "U1",
            "transcript": "Hello!",
            "turn_index": 0
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert "reply" in data
    assert "action" in data


def test_policies_endpoint(client):
    """Test listing policies."""
    response = client.get("/api/policies")
    assert response.status_code == 200
    data = response.json()
    assert "count" in data
    assert data["count"] > 0