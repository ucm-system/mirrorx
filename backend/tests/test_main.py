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
        exposed = resp.headers.get("access-control-expose-headers", "")
        assert "X-Request-ID" in exposed


class TestHealthEndpoint:
    """Health check details."""

    def test_health_returns_version(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "version" in data
        assert data["status"] == "ok"


class TestApiDiscoveryAndDocs:
    def test_discovery_returns_stable_links(self, client):
        resp = client.get("/api")
        assert resp.status_code == 200
        data = resp.json()
        assert data["service"] == "MirrorX"
        assert data["links"]["openapi"] == "/openapi.json"
        assert data["links"]["llms"] == "/llms.txt"
        assert data["links"]["agent_health"] == "/api/agent/health"

    def test_interactive_docs_are_available(self, client):
        swagger = client.get("/docs")
        redoc = client.get("/redoc")
        assert swagger.status_code == 200
        assert "swagger-ui" in swagger.text
        assert redoc.status_code == 200
        assert "redoc" in redoc.text.lower()

    def test_openapi_contains_agent_and_sse_contracts(self, client):
        resp = client.get("/openapi.json")
        assert resp.status_code == 200
        spec = resp.json()
        assert "/api/agent/import" in spec["paths"]
        assert "/api/agent/status/{task_id}" in spec["paths"]
        assert "/api" in spec["paths"]
        assert {"sync-tasks", "agent-api", "system"}.issubset(
            {tag["name"] for tag in spec["tags"]}
        )

        stream = spec["paths"]["/api/tasks/{task_id}/logs/stream"]["get"]
        assert "text/event-stream" in stream["responses"]["200"]["content"]
        stats = spec["paths"]["/api/tasks/stats"]["get"]["responses"]["200"]
        assert "application/json" in stats["content"]
        assert "AgentImportResponse" in spec["components"]["schemas"]
        assert "StatsResponse" in spec["components"]["schemas"]


class TestRequestId:
    def test_generated_id_matches_domain_error_body(self, client):
        resp = client.get("/api/tasks/999999")
        assert resp.status_code == 404
        request_id = resp.headers["x-request-id"]
        assert request_id
        assert resp.json()["request_id"] == request_id

    def test_caller_id_is_preserved(self, client):
        resp = client.get("/api/health", headers={"X-Request-ID": "agent-run-42"})
        assert resp.headers["x-request-id"] == "agent-run-42"

    def test_rate_limit_response_has_same_request_id(self, client):
        from app.main import _rate_limit_store

        _rate_limit_store.clear()
        try:
            with patch("app.main.settings.RATE_LIMIT_REQUESTS_PER_MINUTE", 1):
                first = client.get("/api")
                limited = client.get("/api", headers={"X-Request-ID": "limited-42"})
            assert first.status_code == 200
            assert limited.status_code == 429
            assert limited.headers["x-request-id"] == "limited-42"
            assert limited.headers["retry-after"] == "60"
            assert limited.json()["request_id"] == "limited-42"
            assert limited.json()["error"]["code"] == "RATE_LIMITED"
        finally:
            _rate_limit_store.clear()


class TestReadiness:
    def test_ready_when_dependencies_are_available(self, client):
        with patch("app.main.shutil.which", return_value="/usr/bin/skopeo"), \
             patch("app.scheduler.scheduler") as scheduler:
            scheduler.running = True
            resp = client.get("/api/ready")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    def test_degraded_when_skopeo_is_missing(self, client):
        with patch("app.main.shutil.which", return_value=None), \
             patch("app.scheduler.scheduler") as scheduler:
            scheduler.running = True
            resp = client.get("/api/ready")
        assert resp.status_code == 503
        assert resp.json()["status"] == "degraded"
        assert resp.json()["checks"]["skopeo"]["status"] == "not_found"
