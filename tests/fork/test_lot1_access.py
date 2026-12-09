"""Niveaux d'accès (S21) appliqués côté serveur."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import Unauthorized

from custom_components.roommind import websocket_api as ws
from custom_components.roommind.const import DOMAIN
from custom_components.roommind.switch import (
    RoomMindClimateControlSwitch,
    RoomMindCoverAutoSwitch,
    RoomMindGlobalClimateControlSwitch,
    RoomMindVacationSwitch,
)

_list_rooms = ws.websocket_list_rooms.__wrapped__
_save_room = ws.websocket_save_room.__wrapped__
_override_set = ws.websocket_override_set.__wrapped__
_override_clear = ws.websocket_override_clear.__wrapped__
_covers_clear = ws.websocket_covers_clear_override.__wrapped__


@pytest.fixture
def connection():
    return MagicMock()


@pytest.fixture
def user_connection(connection):
    connection.user.is_admin = False
    return connection


@pytest.fixture
def ws_hass(hass, store):
    hass.data[DOMAIN] = {"store": store}
    return hass


@pytest.mark.parametrize("handler_name", ["websocket_get_settings", "websocket_get_analytics"])
def test_reading_settings_and_analytics_needs_an_admin(handler_name):
    """Réglages et historique/analytics sont réservés aux admins."""
    conn = MagicMock()
    conn.user.is_admin = False
    hass = MagicMock()
    with pytest.raises(Unauthorized):
        getattr(ws, handler_name)(hass, conn, {"id": 1, "type": "x", "area_id": "a"})
    hass.async_create_background_task.assert_not_called()


@pytest.mark.asyncio
async def test_non_admin_list_rooms_is_a_reduced_view(ws_hass, store, user_connection):
    """Un non-admin reçoit l'état de pilotage, sans config sensible ni présence."""
    await store.async_load()
    await store.async_save_room(
        "living",
        {
            "display_name": "Living",
            "temperature_sensor": "sensor.t",
            "presence_persons": ["person.alice"],
            "occupancy_sensors": ["binary_sensor.motion"],
            "devices": [{"entity_id": "climate.trv", "type": "trv", "role": "primary"}],
            "schedules": [{"entity_id": "schedule.living"}],
        },
    )

    await _list_rooms(ws_hass, user_connection, {"id": 1, "type": "roommind/rooms/list"})

    payload = user_connection.send_result.call_args[0][1]
    room = payload["rooms"]["living"]
    # The card gets what it needs to offer the controls ...
    for key in (
        "area_id",
        "display_name",
        "devices",
        "climate_mode",
        "climate_control_enabled",
        "is_outdoor",
        "comfort_heat",
        "comfort_cool",
        "eco_heat",
        "eco_cool",
        "schedules",
        "live",
    ):
        assert key in room
    assert room["area_id"] == "living"
    assert room["devices"] == [{"entity_id": "climate.trv", "type": "trv"}]
    assert room["schedules"] == [{"entity_id": "schedule.living"}]
    # ... but no personal data or hidden config.
    assert "temperature_sensor" not in room
    assert "presence_away" not in room["live"]
    assert "occupancy_vacant" not in room["live"]
    assert "override_suppressed" not in room["live"]
    assert "presence_persons" not in str(payload)
    assert "person." not in str(payload)
    assert "control_mode" not in payload
    assert "vacation_until" not in payload
    assert payload["climate_control_active"] is True


@pytest.mark.asyncio
async def test_admin_list_rooms_keeps_config(ws_hass, store, connection):
    """Un admin garde la vue complète."""
    connection.user.is_admin = True
    await store.async_load()
    await store.async_save_room("living", {"temperature_sensor": "sensor.t", "presence_persons": ["person.alice"]})

    await _list_rooms(ws_hass, connection, {"id": 1, "type": "roommind/rooms/list"})

    room = connection.send_result.call_args[0][1]["rooms"]["living"]
    assert room["temperature_sensor"] == "sensor.t"
    assert "presence_away" in room["live"]


@pytest.mark.asyncio
async def test_non_admin_can_set_and_clear_an_override(ws_hass, store, user_connection):
    """Poser puis annuler un override reste ouvert sur une pièce existante."""
    await store.async_load()
    await store.async_save_room("living", {"thermostats": ["climate.trv"], "comfort_temp": 21.0})

    await _override_set(
        ws_hass,
        user_connection,
        {"id": 2, "type": "roommind/override/set", "area_id": "living", "override_type": "boost", "duration": 1},
    )
    user_connection.send_error.assert_not_called()
    assert store.get_room("living")["override_heat"] == 21.0

    await _override_clear(ws_hass, user_connection, {"id": 3, "type": "roommind/override/clear", "area_id": "living"})
    user_connection.send_error.assert_not_called()
    assert store.get_room("living")["override_heat"] is None


@pytest.mark.asyncio
async def test_non_admin_cannot_override_an_unknown_room(ws_hass, store, user_connection):
    await store.async_load()
    await _override_set(
        ws_hass,
        user_connection,
        {"id": 2, "type": "roommind/override/set", "area_id": "nope", "override_type": "boost", "duration": 1},
    )
    assert user_connection.send_error.call_args.args[1] == "not_found"


@pytest.mark.asyncio
async def test_non_admin_can_clear_the_cover_override(ws_hass, store, user_connection):
    await store.async_load()
    await store.async_save_room("living", {"covers": ["cover.living"]})
    await _covers_clear(
        ws_hass, user_connection, {"id": 4, "type": "roommind/covers/clear_override", "area_id": "living"}
    )
    user_connection.send_error.assert_not_called()


@pytest.mark.asyncio
async def test_non_admin_room_save_returns_no_config(ws_hass, store, user_connection):
    """The save reply never hands the room config back to a non-admin (S21)."""
    await store.async_load()
    await store.async_save_room("living", {"thermostats": ["climate.trv"], "presence_persons": ["person.alice"]})

    await _save_room(
        ws_hass,
        user_connection,
        {"id": 9, "type": "roommind/rooms/save", "area_id": "living", "climate_mode": "heat_only"},
    )

    user_connection.send_error.assert_not_called()
    user_connection.send_result.assert_called_once_with(9, {"success": True})
    assert "presence_persons" not in str(user_connection.send_result.call_args)


@pytest.mark.asyncio
async def test_non_admin_room_save_without_field_is_refused(ws_hass, store, user_connection):
    await store.async_load()
    await store.async_save_room("living", {"thermostats": ["climate.trv"]})

    await _save_room(ws_hass, user_connection, {"id": 10, "type": "roommind/rooms/save", "area_id": "living"})

    assert user_connection.send_error.call_args.args[1] == "invalid_format"


@pytest.fixture
def switch_coordinator(hass):
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.async_request_refresh = AsyncMock()
    store = MagicMock()
    store.async_save_settings = AsyncMock()
    store.async_update_room = AsyncMock()
    hass.data[DOMAIN] = {"store": store}
    hass.auth.async_get_user = AsyncMock()
    return coordinator


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("entity_cls", "args"),
    [
        (RoomMindCoverAutoSwitch, ("living",)),
        (RoomMindVacationSwitch, ()),
        (RoomMindGlobalClimateControlSwitch, ()),
    ],
)
async def test_configuration_switches_refuse_a_non_admin(switch_coordinator, entity_cls, args):
    """Vacances, contrôle global et automatisme des volets restent des écritures de config (S21)."""
    switch_coordinator.hass.auth.async_get_user.return_value = SimpleNamespace(is_admin=False)
    entity = entity_cls(switch_coordinator, *args)
    entity.async_set_context(Context(user_id="user-1"))

    with pytest.raises(Unauthorized):
        await entity.async_turn_on()

    switch_coordinator.hass.data[DOMAIN]["store"].async_save_settings.assert_not_called()
    switch_coordinator.hass.data[DOMAIN]["store"].async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_configuration_switch_allows_an_admin(switch_coordinator):
    switch_coordinator.hass.auth.async_get_user.return_value = SimpleNamespace(is_admin=True)
    entity = RoomMindVacationSwitch(switch_coordinator)
    entity.async_set_context(Context(user_id="admin-1"))

    await entity.async_turn_on()

    switch_coordinator.hass.data[DOMAIN]["store"].async_save_settings.assert_awaited_once()


@pytest.mark.asyncio
async def test_configuration_switch_allows_a_call_without_user(switch_coordinator):
    entity = RoomMindVacationSwitch(switch_coordinator)

    await entity.async_turn_on()

    switch_coordinator.hass.data[DOMAIN]["store"].async_save_settings.assert_awaited_once()
    switch_coordinator.hass.auth.async_get_user.assert_not_called()


@pytest.mark.asyncio
async def test_room_activation_switch_stays_open_to_a_non_admin(switch_coordinator):
    switch_coordinator.hass.auth.async_get_user.return_value = SimpleNamespace(is_admin=False)
    entity = RoomMindClimateControlSwitch(switch_coordinator, "living")
    entity.async_set_context(Context(user_id="user-1"))

    await entity.async_turn_on()

    switch_coordinator.hass.data[DOMAIN]["store"].async_update_room.assert_awaited_once()
