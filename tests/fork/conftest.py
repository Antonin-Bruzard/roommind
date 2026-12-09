"""Fixtures for the fork tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from custom_components.roommind.fork.store import ForkStore
from tests.test_room_climate import setup  # noqa: F401


@pytest.fixture
def fork_store(hass):
    """Fork store with a mocked HA storage backend."""
    store = ForkStore(hass)
    store._store = AsyncMock()
    store._store.async_load = AsyncMock(return_value=None)
    store._store.async_save = AsyncMock()
    return store
