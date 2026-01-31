"""Pytest fixtures scoped to integration tests."""

from __future__ import annotations

import pytest

from tests.fixtures import skip_if_db_unavailable


@pytest.fixture(autouse=True, scope="session")
def _skip_integration_when_db_unavailable() -> None:
    # Integration tests rely on a live DATABASE_URL; skip cleanly when not configured.
    skip_if_db_unavailable()
