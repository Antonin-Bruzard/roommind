"""Durcissement des entrées (S19) : les durées d'override restent bornées côté serveur."""

from __future__ import annotations

import pytest
import voluptuous as vol

from custom_components.roommind.websocket_api import websocket_override_set

_override_schema = websocket_override_set._ws_schema
_BASE = {"type": "roommind/override/set", "id": 1, "area_id": "a", "override_type": "boost"}


@pytest.mark.parametrize("hours", [0, -1, float("nan"), float("inf"), float("-inf"), "nan", "inf", 24.0001])
def test_override_duration_outside_bounds_is_refused(hours):
    """inf, nan, zéro, négatif et plus de 24 h sont refusés à la validation."""
    with pytest.raises(vol.Invalid):
        _override_schema({**_BASE, "duration": hours})


@pytest.mark.parametrize("hours", [0.5, 1, 24])
def test_valid_override_duration_is_accepted(hours):
    assert _override_schema({**_BASE, "duration": hours})["duration"] == hours


def test_override_without_duration_is_bounded_by_the_store():
    assert "duration" not in _override_schema(dict(_BASE))
