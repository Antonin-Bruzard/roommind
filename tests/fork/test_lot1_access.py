"""Niveaux d'accès (S21) appliqués côté serveur."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from homeassistant.exceptions import Unauthorized

from custom_components.roommind import websocket_api as ws
from custom_components.roommind.const import DOMAIN

_list_rooms = ws.websocket_list_rooms.__wrapped__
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
    """Un non-admin ne reçoit que l'état des pièces, sans config ni présence."""
    await store.async_load()
    await store.async_save_room(
        "living",
        {
            "display_name": "Living",
            "temperature_sensor": "sensor.t",
            "presence_persons": ["person.alice"],
            "occupancy_sensors": ["binary_sensor.motion"],
            "devices": [{"entity_id": "climate.trv", "type": "trv"}],
        },
    )

    await _list_rooms(ws_hass, user_connection, {"id": 1, "type": "roommind/rooms/list"})

    payload = user_connection.send_result.call_args[0][1]
    room = payload["rooms"]["living"]
    assert set(room) == {"display_name", "live"}
    assert room["display_name"] == "Living"
    assert "temperature_sensor" not in room
    assert "devices" not in room
    assert "presence_away" not in room["live"]
    assert "occupancy_vacant" not in room["live"]
    assert "presence_persons" not in str(payload)
    assert "person." not in str(payload)
    assert "control_mode" not in payload
    assert "vacation_until" not in payload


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
