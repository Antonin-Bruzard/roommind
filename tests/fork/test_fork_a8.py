"""A8 : fork non configure = comportement identique a l'amont."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.roommind import binary_sensor, sensor, switch
from custom_components.roommind.const import DOMAIN
from custom_components.roommind.fork import (
    async_adjust_room,
    async_adjust_schedule_blocks,
    async_setup_entities,
    async_setup_entry,
    resolve_schedule_block_state,
)


@pytest.mark.asyncio
async def test_adjust_room_is_a_noop(hass):
    room = {"area_id": "bureau", "comfort_heat": 20.0}
    settings = {"control_mode": "mpc"}
    adjusted_room, adjusted_settings = await async_adjust_room(hass, room, settings)
    assert adjusted_room is room
    assert adjusted_settings is settings


@pytest.mark.asyncio
async def test_adjust_schedule_blocks_is_a_noop(hass):
    blocks = {"blocks": []}
    assert await async_adjust_schedule_blocks(hass, {"area_id": "bureau"}, blocks) is blocks
    assert await async_adjust_schedule_blocks(hass, {"area_id": "bureau"}, None) is None


def test_resolve_block_state_is_a_noop():
    room = {"area_id": "bureau"}
    assert resolve_schedule_block_state(room, None, True, False) == (True, False)
    assert resolve_schedule_block_state(room, {"blocks": []}, False, True) == (False, True)


@pytest.mark.asyncio
async def test_setup_entities_adds_nothing(hass, mock_config_entry):
    add_entities = MagicMock()
    result = await async_setup_entities(hass, mock_config_entry, add_entities, "sensor")
    assert result is None
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_setup_entry_loads_store_and_registers_once(hass, mock_config_entry):
    hass.data = {}
    with (
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands") as register,
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
    ):
        unload = await async_setup_entry(hass, mock_config_entry)

    assert hass.data[DOMAIN]["fork"].is_configured() is False
    register.assert_called_once()
    unload()
    assert "fork" not in hass.data[DOMAIN]


@pytest.mark.asyncio
async def test_setup_entry_is_idempotent(hass, mock_config_entry):
    hass.data = {}
    with (
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands") as register,
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
    ):
        await async_setup_entry(hass, mock_config_entry)
        store = hass.data[DOMAIN]["fork"]
        await async_setup_entry(hass, mock_config_entry)

    assert hass.data[DOMAIN]["fork"] is store
    register.assert_called_once()


@pytest.mark.asyncio
async def test_sensor_entities_unchanged(hass, mock_config_entry, store):
    await store.async_load()
    await store.async_save_room("room_a", {"thermostats": ["climate.trv1"]})
    coordinator = MagicMock()
    coordinator.data = {"rooms": {}}
    hass.data[DOMAIN] = {mock_config_entry.entry_id: coordinator, "store": store}
    add_entities = MagicMock()

    await sensor.async_setup_entry(hass, mock_config_entry, add_entities)

    assert len(add_entities.call_args[0][0]) == 2


@pytest.mark.asyncio
async def test_switch_entities_unchanged(hass, mock_config_entry, store):
    await store.async_load()
    await store.async_save_room("room_a", {"thermostats": ["climate.trv1"]})
    coordinator = MagicMock()
    coordinator.data = {"rooms": {}}
    hass.data[DOMAIN] = {mock_config_entry.entry_id: coordinator, "store": store}
    add_entities = MagicMock()

    await switch.async_setup_entry(hass, mock_config_entry, add_entities)

    assert len(add_entities.call_args[0][0]) == 3


@pytest.mark.asyncio
async def test_binary_sensor_entities_unchanged(hass, mock_config_entry, store):
    await store.async_load()
    await store.async_save_room("room_a", {"thermostats": ["climate.trv1"]})
    coordinator = MagicMock()
    coordinator.data = {"rooms": {}}
    hass.data[DOMAIN] = {mock_config_entry.entry_id: coordinator, "store": store}
    add_entities = MagicMock()

    await binary_sensor.async_setup_entry(hass, mock_config_entry, add_entities)

    add_entities.assert_not_called()
