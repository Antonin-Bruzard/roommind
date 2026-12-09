"""S13/S20 : les donnees du fork (personne, reveil) restent hors des exports."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from unittest.mock import MagicMock

import pytest

from custom_components.roommind.const import DOMAIN
from custom_components.roommind.diagnostics import async_get_config_entry_diagnostics
from custom_components.roommind.fork.store import SECTION_WAKE
from tests.test_diagnostics import _make_coordinator

WAKE_TIME = datetime(2026, 1, 1, 5, 50, tzinfo=UTC)


@pytest.mark.asyncio
async def test_fork_personal_data_absent_from_diagnostics(hass, mock_config_entry, fork_store):
    room_store = MagicMock()
    room_store.get_settings.return_value = {}
    room_store.get_rooms.return_value = {"piece_exemple": {"thermostats": ["climate.trv"]}}
    coordinator = _make_coordinator(rooms={})

    await fork_store.async_set_section(
        SECTION_WAKE,
        {
            "rooms": {
                "piece_exemple": {
                    "persons": [{"person_entity": "person.alice", "sources": ["sensor.alice_next_alarm"]}],
                    "window_start": "04:00:00",
                    "window_end": "11:00:00",
                    "min_comfort_minutes": 60,
                }
            }
        },
    )
    await fork_store.async_remember_wakeup("person.alice", date(2026, 1, 1), WAKE_TIME)

    hass.data[DOMAIN] = {"store": room_store, "coordinator": coordinator, "fork": fork_store}

    result = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    exported = json.dumps(result, default=str)

    assert "person.alice" not in exported
    assert "sensor.alice_next_alarm" not in exported
    assert WAKE_TIME.isoformat() not in exported
    assert "05:50" not in exported


@pytest.mark.asyncio
async def test_s20_guest_config_absent_from_diagnostics(hass, mock_config_entry, fork_store):
    """S20 : la configuration et l'etat du mode invite ne sortent pas non plus."""
    room_store = MagicMock()
    room_store.get_settings.return_value = {}
    room_store.get_rooms.return_value = {"piece_exemple": {"thermostats": ["climate.trv"]}}
    coordinator = _make_coordinator(rooms={})

    await fork_store.async_set_section(
        "guest",
        {
            "guest_rooms": ["piece_invites"],
            "guest_schedules": {"piece_invites": "schedule.guest_invites"},
            "end_date": "2099-12-31",
        },
    )
    await fork_store.async_set_guest_mode_active(True)

    hass.data[DOMAIN] = {"store": room_store, "coordinator": coordinator, "fork": fork_store}

    result = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    exported = json.dumps(result, default=str)

    assert "piece_invites" not in exported
    assert "schedule.guest_invites" not in exported
    assert "2099-12-31" not in exported
