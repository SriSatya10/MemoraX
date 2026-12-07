"""Shared pytest fixtures ensuring local .env overrides do not break offline tests."""

import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def _isolate_test_settings(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    """Ensure offline unit/API tests run deterministically regardless of local .env values."""
    is_postgres = request.node.get_closest_marker("postgres") is not None
    is_gemini = request.node.get_closest_marker("gemini") is not None
    if not is_postgres:
        monkeypatch.setenv("GOOGLE_AUTH_ENABLED", "false")
        monkeypatch.setenv("REPOSITORY_BACKEND", "in_memory")
    if not is_gemini:
        monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
