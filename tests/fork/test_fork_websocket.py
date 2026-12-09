"""Tests des commandes WebSocket du fork : admin, schemas, references."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import Unauthorized

from custom_components.roommind.const import DOMAIN
from custom_components.roommind.fork import websocket as fork_ws

_get = fork_ws.websocket_fork_config_get.__wrapped__.__wrapped__
_set = fork_ws.websocket_fork_config_set.__wrapped__.__wrapped__

ENTITY_IDS = (
    "person.alice",
    "sensor.alice_next_alarm",
    "schedule.guest",
)
ROOM_IDS = {"piece_exemple", "piece_invites"}


def _future_date() -> str:
    return (date.today() + timedelta(days=30)).isoformat()


@pytest.fixture
def connection():
    conn = MagicMock()
    conn.user.is_admin = True
    return conn


@pytest.fixture
def room_store():
    store = MagicMock()
    store.get_room.side_effect = lambda area_id: {"area_id": area_id} if area_id in ROOM_IDS else None
    return store


@pytest.fixture
def ws_hass(hass, fork_store, room_store):
    hass.data[DOMAIN] = {"store": room_store, "fork": fork_store}
    hass.states.get = {entity_id: MagicMock() for entity_id in ENTITY_IDS}.get
    registry = MagicMock()
    registry.async_get_area.side_effect = lambda area_id: (
        SimpleNamespace(area_id=area_id) if area_id in ROOM_IDS else None
    )
    with patch("custom_components.roommind.fork.websocket.ar.async_get", return_value=registry):
        yield hass


def _msg_set(section, config):
    return {"id": 1, "type": fork_ws.WS_CONFIG_SET, "section": section, "config": config}


def _wake_config():
    return {
        "rooms": {
            "piece_exemple": {
                "persons": [{"person_entity": "person.alice", "sources": ["sensor.alice_next_alarm"]}],
                "window_start": "04:00",
                "window_end": "11:00",
                "min_comfort_minutes": 60,
            }
        }
    }


def _guest_config():
    return {
        "guest_rooms": ["piece_invites"],
        "guest_schedules": {"piece_invites": "schedule.guest"},
        "end_date": None,
    }


@pytest.mark.parametrize("handler", [fork_ws.websocket_fork_config_get, fork_ws.websocket_fork_config_set])
def test_commands_need_an_admin(handler):
    """Un non-admin est refuse avant le handler (S6)."""
    conn = MagicMock()
    conn.user.is_admin = False
    hass = MagicMock()
    with pytest.raises(Unauthorized):
        handler(hass, conn, {"id": 1, "type": "x", "section": "wake", "config": {}})
    hass.async_create_background_task.assert_not_called()


@pytest.mark.asyncio
async def test_get_returns_config(ws_hass, connection):
    await _get(ws_hass, connection, {"id": 1, "type": fork_ws.WS_CONFIG_GET})
    connection.send_result.assert_called_once()
    result = connection.send_result.call_args[0][1]
    assert result["wake"]["rooms"] == {}
    assert result["guest"]["guest_rooms"] == []


@pytest.mark.asyncio
async def test_get_without_store(connection):
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    await _get(hass, connection, {"id": 1, "type": fork_ws.WS_CONFIG_GET})
    assert connection.send_error.call_args.args[1] == "not_found"


@pytest.mark.asyncio
async def test_get_fork_store_absent(hass):
    hass.data = {DOMAIN: {}}
    assert fork_ws.get_fork_store(hass) is None


@pytest.mark.asyncio
async def test_set_wake_section(ws_hass, connection, fork_store):
    await _set(ws_hass, connection, _msg_set("wake", _wake_config()))
    connection.send_error.assert_not_called()
    assert fork_store.get_wake_room("piece_exemple")["persons"][0]["person_entity"] == "person.alice"


@pytest.mark.asyncio
async def test_set_guest_section(ws_hass, connection, fork_store):
    await _set(ws_hass, connection, _msg_set("guest", _guest_config()))
    connection.send_error.assert_not_called()
    assert fork_store.get_guest()["guest_rooms"] == ["piece_invites"]


@pytest.mark.asyncio
async def test_set_guest_section_refreshes_the_switch_attributes(ws_hass, connection, fork_store):
    """config/set emet le signal qui met a jour les attributs de l'interrupteur."""
    with patch("custom_components.roommind.fork.websocket.async_dispatcher_send") as send:
        await _set(ws_hass, connection, _msg_set("guest", _guest_config()))

    send.assert_any_call(ws_hass, fork_ws.SIGNAL_GUEST_UPDATED)
    send.assert_any_call(ws_hass, fork_ws.SIGNAL_FORK_UPDATED)


@pytest.mark.asyncio
async def test_set_wake_section_signals_entities_but_not_guest_attributes(ws_hass, connection):
    with patch("custom_components.roommind.fork.websocket.async_dispatcher_send") as send:
        await _set(ws_hass, connection, _msg_set("wake", _wake_config()))

    send.assert_called_once_with(ws_hass, fork_ws.SIGNAL_FORK_UPDATED)


@pytest.mark.asyncio
async def test_set_without_store(connection):
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    await _set(hass, connection, _msg_set("wake", _wake_config()))
    assert connection.send_error.call_args.args[1] == "not_found"


@pytest.mark.asyncio
async def test_set_invalid_schema_refused(ws_hass, connection):
    await _set(ws_hass, connection, _msg_set("wake", {"rooms": {"piece_exemple": {"min_comfort_minutes": 0}}}))
    assert connection.send_error.call_args.args[1] == "invalid_format"
    # No entity data in the error (S9).
    assert "person" not in connection.send_error.call_args.args[2]


@pytest.mark.asyncio
async def test_set_unknown_person_refused(ws_hass, connection, fork_store):
    config = _wake_config()
    config["rooms"]["piece_exemple"]["persons"][0]["person_entity"] = "person.bob"
    await _set(ws_hass, connection, _msg_set("wake", config))
    assert connection.send_error.call_args.args[1] == "invalid_format"
    assert fork_store.is_configured() is False


@pytest.mark.asyncio
async def test_set_unknown_source_refused(ws_hass, connection):
    config = _wake_config()
    config["rooms"]["piece_exemple"]["persons"][0]["sources"] = ["sensor.unknown"]
    await _set(ws_hass, connection, _msg_set("wake", config))
    assert connection.send_error.call_args.args[1] == "invalid_format"


@pytest.mark.asyncio
async def test_set_unknown_wake_area_refused(ws_hass, connection):
    config = _wake_config()
    config["rooms"]["piece_inconnue"] = config["rooms"].pop("piece_exemple")
    await _set(ws_hass, connection, _msg_set("wake", config))
    assert connection.send_error.call_args.args[1] == "invalid_format"


@pytest.mark.asyncio
async def test_set_area_that_is_not_a_roommind_room_refused(ws_hass, connection, room_store):
    room_store.get_room.side_effect = None
    room_store.get_room.return_value = None
    await _set(ws_hass, connection, _msg_set("wake", _wake_config()))
    assert connection.send_error.call_args.args[1] == "invalid_format"


@pytest.mark.asyncio
async def test_set_unknown_guest_area_refused(ws_hass, connection):
    await _set(ws_hass, connection, _msg_set("guest", {"guest_rooms": ["piece_inconnue"]}))
    assert connection.send_error.call_args.args[1] == "invalid_format"


@pytest.mark.freeze_time("2026-06-21 12:00:00", tz_offset=0)
@pytest.mark.asyncio
async def test_set_past_guest_end_date_refused(ws_hass, connection):
    config = _guest_config()
    config["end_date"] = "2026-06-20"
    await _set(ws_hass, connection, _msg_set("guest", config))
    assert connection.send_error.call_args.args[1] == "invalid_format"


@pytest.mark.asyncio
async def test_set_unknown_schedule_refused(ws_hass, connection):
    config = _guest_config()
    config["guest_schedules"]["piece_invites"] = "schedule.unknown"
    await _set(ws_hass, connection, _msg_set("guest", config))
    assert connection.send_error.call_args.args[1] == "invalid_format"


def test_register_commands(hass):
    with patch("custom_components.roommind.fork.websocket.websocket_api.async_register_command") as register:
        fork_ws.async_register_fork_websocket_commands(hass)
    assert register.call_count == 2


@pytest.mark.asyncio
async def test_store_setter_is_awaited(ws_hass, connection, fork_store):
    fork_store.async_set_section = AsyncMock(return_value={"wake": {"rooms": {}}, "guest": {}})
    await _set(ws_hass, connection, _msg_set("wake", _wake_config()))
    fork_store.async_set_section.assert_awaited_once()
