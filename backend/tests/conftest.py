"""Pytest fixtures for the Anime Tracker backend.

Every test gets a throwaway SQLite file through ``TRACKER_DB_PATH`` so the
real ``tracker.db`` in the project root is never touched by the test suite.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_DB_PATH", str(tmp_path / "test-tracker.db"))
    with TestClient(app) as test_client:
        yield test_client
