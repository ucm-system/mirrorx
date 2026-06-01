"""Tests for the FastAPI app lifecycle: startup, shutdown, middleware."""

import pytest
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient

from tests.conftest import engine, _override_get_db


class TestAppLifecycle:
    """Validate startup and shutdown behavior."""

    def test_health_endpoint_works(self, client):
        """Health endpoint returns ok after startup."""
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"


class TestCORS:
    """Validate CORS middleware configuration."""

    def test_cors_headers(self, client):
        """Responses include CORS headers when Origin is set."""
        resp = client.get(
            "/api/health",
            headers={"Origin": "http://localhost:3000"},
        )
        assert resp.status_code == 200
        # When allow_origins=["*"], Starlette returns "*" (not the specific origin)
        # because allow_credentials=False for security
        assert resp.headers.get("access-control-allow-origin") == "*"


class TestHealthEndpoint:
    """Health check details."""

    def test_health_returns_version(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "version" in data
        assert data["status"] == "ok"
