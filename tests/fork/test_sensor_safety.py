"""Repli sur pour des capteurs invalides ou perimes (S18), cote coordinateur."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.roommind.const import MODE_HEATING, MODE_IDLE
from custom_components.roommind.fork import SENSOR_INVALID, SENSOR_STALE, sanitize_thermal_data
from custom_components.roommind.store import RoomMindStore
from tests.coordinator.conftest import SAMPLE_ROOM, _create_coordinator, _make_store_mock, make_mock_states_get

NOW = datetime.now(UTC)
CLIMATE_ATTRS = {
    "hvac_action": "heating",
    "current_temperature": 18.0,
    "temperature": 21.0,
    "min_temp": 5,
    "max_temp": 30,
    "hvac_modes": ["off", "heat"],
}


def _temp_state(value: str, reported: datetime) -> MagicMock:
    state = MagicMock()
    state.state = value
    state.attributes = {}
    state.last_reported = reported
    state.last_updated = reported
    return state


def _states_get(value: str, reported: datetime):
    base = make_mock_states_get(
        temp=None,
        humidity="55.0",
        outdoor_temp="5.0",
        extra={"climate.living_room": ("heat", CLIMATE_ATTRS)},
    )

    def _get(entity_id):
        if entity_id == "sensor.living_room_temp":
            return _temp_state(value, reported)
        return base(entity_id)

    return _get


def _make_coordinator(hass, mock_config_entry, value: str, reported: datetime):
    store = _make_store_mock({"living_room_abc12345": SAMPLE_ROOM})
    hass.data = {"roommind": {"store": store}}
    hass.services.async_call = AsyncMock()
    hass.states.get = MagicMock(side_effect=_states_get(value, reported))
    return _create_coordinator(hass, mock_config_entry)


def _climate_calls(hass) -> list:
    return [call for call in hass.services.async_call.call_args_list if call.args and call.args[0] == "climate"]


def _assert_no_heat_or_boost(hass, target: float = 21.0) -> None:
    """No heating/cooling mode and no setpoint above the room target is sent."""
    for call in _climate_calls(hass):
        service, data = call.args[1], call.args[2]
        if service == "set_hvac_mode":
            assert data.get("hvac_mode") not in ("heat", "cool", "heat_cool", "auto")
        elif service == "set_temperature":
            for attr in ("temperature", "target_temp_low", "target_temp_high"):
                value = data.get(attr)
                if value is not None:
                    assert value <= target, f"boost setpoint {attr}={value} sent in safe fallback"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    ["nan", "inf", "-inf", "not_a_number", "90.0", "-40.0"],
    ids=["nan", "inf", "-inf", "text", "too_hot", "too_cold"],
)
async def test_invalid_reading_startup_guard_sends_no_command(hass, mock_config_entry, value):
    coordinator = _make_coordinator(hass, mock_config_entry, value, NOW)
    result = await coordinator._async_update_data()
    room = result["rooms"]["living_room_abc12345"]

    assert room["mode"] == MODE_IDLE
    assert room["sensor_status"] == SENSOR_INVALID
    assert room["current_temp"] is None
    assert _climate_calls(hass) == [], "startup guard must send no climate command"


@pytest.mark.asyncio
async def test_stale_reading_falls_back_without_commands(hass, mock_config_entry):
    coordinator = _make_coordinator(hass, mock_config_entry, "18.0", NOW - timedelta(hours=5))
    result = await coordinator._async_update_data()
    room = result["rooms"]["living_room_abc12345"]

    assert room["mode"] == MODE_IDLE
    assert room["sensor_status"] == SENSOR_STALE
    _assert_no_heat_or_boost(hass)


@pytest.mark.asyncio
async def test_invalid_reading_in_established_regime_stops_without_boost(hass, mock_config_entry):
    """B4: a room already regulating gets a safe shutdown, never a boost command."""
    coordinator = _make_coordinator(hass, mock_config_entry, "18.0", NOW)
    first = await coordinator._async_update_data()
    assert first["rooms"]["living_room_abc12345"]["mode"] == MODE_HEATING
    hass.services.async_call.reset_mock()

    hass.states.get = MagicMock(side_effect=_states_get("nan", NOW))
    result = await coordinator._async_update_data()
    room = result["rooms"]["living_room_abc12345"]

    assert room["mode"] == MODE_IDLE
    assert room["sensor_status"] == SENSOR_INVALID
    _assert_no_heat_or_boost(hass)


@pytest.mark.asyncio
async def test_invalid_reading_after_startup_guard_stops_without_boost(hass, mock_config_entry):
    """B4: past the startup guard an invalid reading is handled like a dropout."""
    import time as _time

    from custom_components.roommind.const import MAX_SENSOR_STALENESS

    coordinator = _make_coordinator(hass, mock_config_entry, "nan", NOW)
    coordinator._startup_ts = _time.monotonic() - MAX_SENSOR_STALENESS - 1
    result = await coordinator._async_update_data()
    room = result["rooms"]["living_room_abc12345"]

    assert room["mode"] == MODE_IDLE
    assert room["sensor_status"] == SENSOR_INVALID
    _assert_no_heat_or_boost(hass)


@pytest.mark.asyncio
async def test_valid_reading_returns_to_normal_regulation(hass, mock_config_entry):
    coordinator = _make_coordinator(hass, mock_config_entry, "nan", NOW)
    invalid = await coordinator._async_update_data()
    assert invalid["rooms"]["living_room_abc12345"]["mode"] == MODE_IDLE

    hass.states.get = MagicMock(side_effect=_states_get("18.0", NOW))
    valid = await coordinator._async_update_data()
    room = valid["rooms"]["living_room_abc12345"]

    assert room["mode"] == MODE_HEATING
    assert room.get("sensor_status") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            "16.0",
            (
                "heating",
                21.0,
                29,
                100,
                [
                    [
                        "climate",
                        "set_temperature",
                        {"entity_id": "climate.living_room", "temperature": 29, "hvac_mode": "heat"},
                    ]
                ],
            ),
        ),
        (
            "18.0",
            (
                "heating",
                21.0,
                29,
                100,
                [
                    [
                        "climate",
                        "set_temperature",
                        {"entity_id": "climate.living_room", "temperature": 29, "hvac_mode": "heat"},
                    ]
                ],
            ),
        ),
        (
            "20.0",
            (
                "heating",
                21.0,
                29,
                100,
                [
                    [
                        "climate",
                        "set_temperature",
                        {"entity_id": "climate.living_room", "temperature": 29, "hvac_mode": "heat"},
                    ]
                ],
            ),
        ),
        (
            "22.0",
            (
                "idle",
                21.0,
                None,
                0,
                [
                    ["climate", "set_temperature", {"entity_id": "climate.living_room", "temperature": 5.0}],
                    ["climate", "set_hvac_mode", {"entity_id": "climate.living_room", "hvac_mode": "off"}],
                ],
            ),
        ),
        (
            "24.0",
            (
                "idle",
                21.0,
                None,
                0,
                [
                    ["climate", "set_temperature", {"entity_id": "climate.living_room", "temperature": 5.0}],
                    ["climate", "set_hvac_mode", {"entity_id": "climate.living_room", "hvac_mode": "off"}],
                ],
            ),
        ),
        (
            "26.0",
            (
                "idle",
                21.0,
                None,
                0,
                [
                    ["climate", "set_temperature", {"entity_id": "climate.living_room", "temperature": 5.0}],
                    ["climate", "set_hvac_mode", {"entity_id": "climate.living_room", "hvac_mode": "off"}],
                ],
            ),
        ),
    ],
    ids=["16", "18", "20", "22", "24", "26"],
)
async def test_healthy_commands_match_v210(hass, mock_config_entry, value, expected):
    """Non-regression: healthy sensors send exactly the v2.1.0 commands.

    Expected values were captured by running this same scenario on the upstream
    v2.1.0 base commit (a56683c), so a healthy reading must regulate identically.
    """
    coordinator = _make_coordinator(hass, mock_config_entry, value, NOW)
    room = (await coordinator._async_update_data())["rooms"]["living_room_abc12345"]

    calls = [[call.args[0], call.args[1], call.args[2]] for call in _climate_calls(hass)]
    observed = (room["mode"], room["target_temp"], room["device_setpoint"], room["heating_power"], calls)
    assert observed == expected


# ---------------------------------------------------------------------------
# Storage corrupt at restart
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_corrupted_thermal_data_is_discarded_per_room_on_load(hass):
    store = RoomMindStore(hass)
    store._store = AsyncMock()
    store._store.async_load = AsyncMock(
        return_value={
            "rooms": {},
            "settings": {},
            "thermal_data": {
                "room_bad": {"x": [math.nan, 1.0], "P": [[math.inf]]},
                "room_good": {"x": [1.0, 2.0], "P": [[0.5]]},
            },
        }
    )
    store._store.async_save = AsyncMock()

    await store.async_load()

    thermal = store.get_thermal_data()
    assert "room_bad" not in thermal
    assert "room_good" in thermal
    store._store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_non_finite_thermal_data_is_never_persisted(hass):
    store = RoomMindStore(hass)
    store._store = AsyncMock()
    store._store.async_save = AsyncMock()

    await store.async_save_thermal_data({"room_bad": {"x": [math.nan]}, "room_good": {"x": [1.0, 2.0]}})

    payload = store._store.async_save.call_args.args[0]
    assert "room_bad" not in payload["thermal_data"]
    assert "room_good" in payload["thermal_data"]


def test_manager_still_creates_models_for_discarded_rooms():
    from custom_components.roommind.control.thermal_model import RoomModelManager

    clean, dropped = sanitize_thermal_data({"room_bad": {"x": [math.inf]}, "room_good": {"x": [1.0]}})
    assert dropped == ["room_bad"]

    manager = RoomModelManager.from_dict(clean)
    assert manager.get_room_ids() == ["room_good"]
    # The corrupted room is regulated again: a fresh model is created on demand.
    assert manager.get_estimator("room_bad") is not None


# ---------------------------------------------------------------------------
# Corrupted stored thermal data (real stored shape: non-finite -> null)
# ---------------------------------------------------------------------------


def _two_rooms_drop_states():
    second = {
        **SAMPLE_ROOM,
        "area_id": "bedroom_abc12345",
        "temperature_sensor": "sensor.bedroom_temp",
        "devices": [{"entity_id": "climate.bedroom", "type": "trv", "role": "auto", "heating_system_type": ""}],
    }
    return {"living_room_abc12345": SAMPLE_ROOM, "bedroom_abc12345": second}


@pytest.mark.asyncio
async def test_corrupted_stored_thermal_data_keeps_all_rooms_regulating(hass, mock_config_entry):
    """B1: nulls (how the store writes non-finite numbers), a wrong shape and text are dropped per room."""
    from custom_components.roommind.control.thermal_model import ThermalEKF

    good = ThermalEKF().to_dict()
    thermal = {
        # Non-finite numbers come back from the store as null.
        "living_room_abc12345": {"ekf_version": 6, "x": [None, 0.5, 1.0, 1.0, 1.0, 1.0, 1.0]},
        "bedroom_abc12345": {"ekf_version": 6, "x": [1, 2, 3, 4, 5], "P": [1, 2, 3, 4, 5], "k_window": "nan"},
        "healthy_room": good,
    }
    store = _make_store_mock(_two_rooms_drop_states())
    store.get_thermal_data.return_value = thermal
    hass.data = {"roommind": {"store": store}}
    hass.services.async_call = AsyncMock()
    hass.states.get = MagicMock(side_effect=_states_get("18.0", NOW))

    coordinator = _create_coordinator(hass, mock_config_entry)
    result = await coordinator._async_update_data()

    # Every configured room is still processed; the corrupt models were reset.
    assert set(result["rooms"]) == {"living_room_abc12345", "bedroom_abc12345"}
    assert "healthy_room" in coordinator._model_manager.get_room_ids()
    # A fresh estimator is built on demand for the discarded room.
    assert coordinator._model_manager.get_estimator("living_room_abc12345") is not None


def test_load_thermal_model_manager_drops_invalid_rooms():
    from custom_components.roommind.control.thermal_model import ThermalEKF

    coordinator = object.__new__(
        __import__("custom_components.roommind.coordinator", fromlist=["RoomMindCoordinator"]).RoomMindCoordinator
    )
    data = {
        "nulls": {"x": [None, 0.5, 1.0, 1.0, 1.0, 1.0, 1.0]},
        "shape": {"x": [1, 2, 3, 4, 5], "P": [1, 2, 3, 4, 5]},
        "text": {"x": ["nan", 1, 2, 3, 4, 5, 6]},
        "good": ThermalEKF().to_dict(),
    }
    manager = coordinator._load_thermal_model_manager(data)
    assert manager.get_room_ids() == ["good"]
