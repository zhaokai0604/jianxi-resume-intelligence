"""Shared pytest configuration — env vars must be set before any app import."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

# Use separate SQLite connections for HTTP requests and analysis workers.
# In-memory SQLite uses one shared connection, so a poll can roll back a worker's write.
_database_dir = None
if "DATABASE_URL" not in os.environ:
    _database_dir = TemporaryDirectory(prefix="resume-ai-tests-")
    database_path = Path(_database_dir.name, "tests.sqlite3").as_posix()
    os.environ["DATABASE_URL"] = f"sqlite:///{database_path}"
os.environ.setdefault("SESSION_SECRET", "test-session-secret")
os.environ.setdefault("ALLOW_REGISTER", "true")
os.environ.setdefault("ADMIN_USERNAME", "sysadmin")
os.environ.setdefault("ADMIN_PASSWORD", "Password1")
os.environ.setdefault("USE_SEMANTIC_MODEL", "false")

from app.core.config import get_settings

get_settings.cache_clear()

import pytest
from fastapi.testclient import TestClient

from app.core.database import Base, engine, init_db
from app.main import app


def pytest_sessionfinish():
    if _database_dir is not None:
        engine.dispose()
        _database_dir.cleanup()


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    init_db()
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)
