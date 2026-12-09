"""Durcissement des entrées (S19) : toutes les écritures d'override sont bornées à 24 h."""

from __future__ import annotations

import time
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.exceptions import ServiceValidationError

from custom_components.roommind.climate import RoomMindOverrideClimate, RoomMindRoomClimate
from custom_components.roommind.const import DOMAIN
from custom_components.roommind.store import RoomMindStore
from custom_components.roommind.websocket_api import websocket_override_set
from tests.test_room_climate import _written

MAX_SECONDS = 24 * 3600
_override_set = websocket_override_set.__wrapped__


def _within_a_day(until: float | None) -> bool:
    now = time.time()
    return until is not None and now <= until <= now + MAX_SECONDS + 1


@pytest.fixture
def ws_hass(hass, store):
    hass.data[DOMAIN] = {"store": store}
    return hass


@pytest.fixture
def connection():
    conn = MagicMock()
    conn.user.is_admin = True
    return conn


@pytest.fixture
def entity_coordinator(hass, store):
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.data = {"rooms": {"living": {"heat_target": 21.0, "mode": "heating"}}}
    coordinator.async_request_refresh = AsyncMock()
    coordinator.clear_override_seed = MagicMock()
    hass.data[DOMAIN] = {"store": store}
    hass.config.units.temperature_unit = UnitOfTemperature.CELSIUS
    hass.states.get = MagicMock(return_value=None)
    return coordinator


# --- Websocket paths ---


@pytest.mark.asyncio
async def test_websocket_override_without_duration_is_bounded(ws_hass, store, connection):
    await store.async_load()
    await store.async_save_room("living", {"thermostats": ["climate.trv"], "comfort_heat": 21.0})

    await _override_set(
        ws_hass,
        connection,
        {"id": 1, "type": "roommind/override/set", "area_id": "living", "override_type": "boost"},
    )

    assert _within_a_day(store.get_room("living")["override_until"])


@pytest.mark.asyncio
async def test_websocket_override_until_next_change_is_bounded(ws_hass, store, connection):
    await store.async_load()
    await store.async_save_room("living", {"thermostats": ["climate.trv"], "comfort_heat": 21.0})

    with patch(
        "custom_components.roommind.websocket_api.next_schedule_change",
        return_value=time.time() + 6 * MAX_SECONDS,
    ):
        await _override_set(
            ws_hass,
            connection,
            {
                "id": 1,
                "type": "roommind/override/set",
                "area_id": "living",
                "override_type": "boost",
                "duration": 1,
                "until_schedule_change": True,
            },
        )

    assert _within_a_day(store.get_room("living")["override_until"])


# --- Store: the single write point ---


@pytest.mark.asyncio
async def test_store_write_bounds_an_override_without_end(store):
    await store.async_load()
    await store.async_save_room("living", {})

    room = await store.async_update_room(
        "living",
        {"override_heat": 21.0, "override_cool": None, "override_until": None, "override_type": "custom"},
    )

    assert _within_a_day(room["override_until"])


@pytest.mark.asyncio
async def test_store_load_bounds_a_stored_override_without_end(hass):
    loaded = RoomMindStore(hass)
    loaded._store = AsyncMock()
    loaded._store.async_load = AsyncMock(
        return_value={
            "rooms": {
                "living": {
                    "area_id": "living",
                    "override_heat": 21.0,
                    "override_cool": None,
                    "override_until": None,
                    "override_type": "custom",
                }
            }
        }
    )
    loaded._store.async_save = AsyncMock()

    await loaded.async_load()

    assert _within_a_day(loaded.get_room("living")["override_until"])
    assert loaded._store.async_save.called


# --- Service path ---


@pytest.mark.asyncio
@pytest.mark.parametrize("duration", [timedelta(hours=24, seconds=1), timedelta(days=2)])
async def test_service_rejects_duration_above_a_day(setup, duration):
    make, _, store, _ = setup
    with pytest.raises(ServiceValidationError):
        await make().async_set_override_with_end({"preset": "eco", "duration": duration})
    store.async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_service_accepts_a_full_day(setup):
    make, _, store, _ = setup
    await make().async_set_override_with_end({"preset": "eco", "duration": timedelta(hours=24)})
    assert _written(store)["override_until"] is not None


@pytest.mark.asyncio
async def test_service_rejects_until_above_a_day(setup):
    from datetime import UTC, datetime

    make, _, store, _ = setup
    with pytest.raises(ServiceValidationError):
        await make().async_set_override_with_end(
            {"preset": "eco", "until": datetime.now(UTC) + timedelta(hours=24, minutes=1)}
        )
    store.async_update_room.assert_not_called()


@pytest.mark.asyncio
async def test_service_accepts_until_a_day_ahead(setup):
    from datetime import UTC, datetime

    make, _, store, _ = setup
    until = datetime.now(UTC) + timedelta(hours=23, minutes=59)
    await make().async_set_override_with_end({"preset": "eco", "until": until})
    assert _written(store)["override_until"] == until.timestamp()


# --- Entity paths write through the store ---


def _room_entity(coordinator):
    return RoomMindRoomClimate(coordinator, "living")


@pytest.mark.asyncio
async def test_service_without_end_writes_a_bounded_override(entity_coordinator, store):
    await store.async_save_room("living", {"climate_mode": "heat_only", "comfort_heat": 21.0, "eco_heat": 17.0})
    with patch.object(RoomMindRoomClimate, "async_write_ha_state"):
        entity = _room_entity(entity_coordinator)
        entity.hass = entity_coordinator.hass
        await entity.async_set_override_with_end({"preset": "eco"})
    assert _within_a_day(store.get_room("living")["override_until"])


@pytest.mark.asyncio
async def test_service_until_next_change_without_schedule_is_bounded(entity_coordinator, store):
    await store.async_save_room("living", {"climate_mode": "heat_only", "comfort_heat": 21.0, "eco_heat": 17.0})
    with patch.object(RoomMindRoomClimate, "async_write_ha_state"):
        entity = _room_entity(entity_coordinator)
        entity.hass = entity_coordinator.hass
        await entity.async_set_override_with_end({"preset": "eco", "until_next_change": True})
    assert _within_a_day(store.get_room("living")["override_until"])


@pytest.mark.asyncio
async def test_room_climate_set_temperature_is_bounded(entity_coordinator, store):
    await store.async_save_room("living", {"climate_mode": "heat_only", "comfort_heat": 21.0, "eco_heat": 17.0})
    with patch.object(RoomMindRoomClimate, "async_write_ha_state"):
        entity = _room_entity(entity_coordinator)
        entity.hass = entity_coordinator.hass
        await entity.async_set_temperature(**{ATTR_TEMPERATURE: 23.0})
    assert _within_a_day(store.get_room("living")["override_until"])


@pytest.mark.asyncio
async def test_legacy_override_entity_is_bounded(entity_coordinator, store):
    await store.async_save_room("living", {"climate_mode": "heat_only", "comfort_heat": 21.0, "eco_heat": 17.0})
    with patch.object(RoomMindOverrideClimate, "async_write_ha_state"):
        entity = RoomMindOverrideClimate(entity_coordinator, "living")
        entity.hass = entity_coordinator.hass
        await entity.async_set_temperature(**{ATTR_TEMPERATURE: 23.0})
    assert _within_a_day(store.get_room("living")["override_until"])
