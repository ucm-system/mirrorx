"""Shared test fixtures for backend unit and integration tests."""

import os
import tempfile
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Use an in-memory SQLite for all tests
TEST_DB_URL = "sqlite://"

engine = create_engine(
    TEST_DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(autouse=True)
def setup_test_db():
    """Create tables before each test, drop after."""
    from app.database import Base
    # Import models to ensure they are registered with Base
    from app.models import SyncTask, SyncLog  # noqa: F401
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def _override_get_db():
    """Yield a test DB session."""
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def db_session():
    """Provide a fresh DB session per test, with rollback cleanup."""
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture(autouse=True)
def worker_db():
    """Point background workers (queue runner, scheduler, execution, repo
    producer) at the in-memory test database.

    Dependency overrides only cover FastAPI request handlers; these modules
    call app.database.SessionLocal directly and would otherwise read/write
    the real sync.db.
    """
    with patch("app.execution.SessionLocal", TestSessionLocal), \
         patch("app.queue_runner.SessionLocal", TestSessionLocal), \
         patch("app.scheduler.SessionLocal", TestSessionLocal), \
         patch("app.features.sync.repo_sync.SessionLocal", TestSessionLocal):
        yield


@pytest.fixture(autouse=True)
def disable_sync_preflight():
    """Turn the sync pre-flight (--dry-run) off in tests by default.

    Tests for sync_image mock the copy subprocess; an enabled preflight would
    consume their mocked stdout first. Preflight behavior is covered by the
    dedicated tests that patch settings.SYNC_PREFLIGHT back to True.
    """
    with patch("app.sync_engine.settings.SYNC_PREFLIGHT", False):
        yield


@pytest.fixture
def client():
    """FastAPI TestClient with test database and mocked scheduler."""
    from app.database import get_db
    from app.main import app

    # Override DB dependency
    app.dependency_overrides[get_db] = _override_get_db

    # Mock scheduler functions to avoid real background jobs
    with patch("app.scheduler.start_scheduler"), \
         patch("app.scheduler.stop_scheduler"):

        with TestClient(app) as test_client:
            yield test_client

    app.dependency_overrides.clear()


@pytest.fixture
def mock_sync_success():
    """Mock sync_image to always succeed."""
    from app.sync_engine import SyncResult

    result = SyncResult(
        success=True,
        output="Copying blob sha256:abc123\nCopying config sha256:def456\nDone.",
        error="",
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
    )

    with patch("app.sync_engine.sync_image", new=AsyncMock(return_value=result)):
        yield result


@pytest.fixture
def mock_sync_failure():
    """Mock sync_image to always fail."""
    from app.sync_engine import SyncResult

    result = SyncResult(
        success=False,
        output="",
        error="Error reading manifest: unauthorized",
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
    )

    with patch("app.sync_engine.sync_image", new=AsyncMock(return_value=result)):
        yield result


@pytest.fixture
def sample_task_payload():
    """Standard task payload for creating tasks in tests."""
    return {
        "source_image": "docker.io/library/nginx:latest",
        "target_image": "registry.example.com/your-project/nginx:latest",
        "schedule": "0 2 * * *",
        "task_type": "scheduled",
        "status": "active",
        "src_tls_verify": True,
        "dest_tls_verify": True,
    }
