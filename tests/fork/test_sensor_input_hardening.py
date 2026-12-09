"""Validation des autres entrées numériques (S18) : prévisions, appareils, EKF."""

from __future__ import annotations

import math
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.roommind.const import MODE_IDLE
from custom_components.roommind.managers.device_setpoint_tracker import _as_float
from custom_components.roommind.managers.weather_manager import WeatherManager
from tests.coordinator.conftest import SAMPLE_ROOM, _create_coordinator, _make_store_mock, make_mock_states_get

# ---------------------------------------------------------------------------
# B2 — weather forecast
# ---------------------------------------------------------------------------


def _weather_manager(hass) -> WeatherManager:
    manager = WeatherManager(hass)
    return manager


def test_forecast_temperature_is_validated(hass):
    manager = _weather_manager(hass)
    forecast = [
        {"temperature": math.nan},
        {"temperature": math.inf},
        {"temperature": "15"},
        {"temperature": "abc"},
        {"summary": "no temperature"},
    ]
    result = manager._convert_forecast_temps(forecast)

    assert "temperature" not in result[0]
    assert "temperature" not in result[1]
    assert result[2]["temperature"] == 15.0
    assert "temperature" not in result[3]
    assert result[4] == {"summary": "no temperature"}


def test_forecast_out_of_bounds_temperature_is_dropped(hass):
    manager = _weather_manager(hass)
    result = manager._convert_forecast_temps([{"temperature": 500}, {"temperature": -100}])
    assert "temperature" not in result[0]
    assert "temperature" not in result[1]


def test_cloud_series_drops_unusable_values(hass):
    series = WeatherManager.extract_cloud_series(
        [
            {"cloud_coverage": math.nan},
            {},
            {"cloud_coverage": "50"},
            {"cloud_coverage": 150},
            {"cloud_coverage": 50},
            {"cloud_coverage": 20},
        ]
    )
    assert series == [None, None, None, None, 50.0, 20.0]


def test_cloud_series_all_unusable_is_none(hass):
    assert WeatherManager.extract_cloud_series([{"cloud_coverage": math.inf}, {"cloud_coverage": "x"}]) is None


# ---------------------------------------------------------------------------
# B3 / m1 — device readings
# ---------------------------------------------------------------------------


def test_setpoint_tracker_rejects_non_finite(hass):
    assert _as_float(math.inf) is None
    assert _as_float(math.nan) is None
    assert _as_float("nan") is None
    assert _as_float("21.5") == 21.5
    assert _as_float(None) is None


def _coordinator_with_states(hass, entry, states_get):
    store = _make_store_mock({"living_room_abc12345": SAMPLE_ROOM})
    hass.data = {"roommind": {"store": store}}
    hass.services.async_call = AsyncMock()
    hass.states.get = MagicMock(side_effect=states_get)
    return _create_coordinator(hass, entry)


def test_validated_celsius_rejects_implausible_device_values(hass, mock_config_entry):
    store = _make_store_mock({})
    hass.data = {"roommind": {"store": store}}
    hass.states.get = MagicMock(side_effect=make_mock_states_get(temp=None))
    coord = _create_coordinator(hass, mock_config_entry)

    assert coord._validated_celsius(500) is None
    assert coord._validated_celsius(math.nan) is None
    assert coord._validated_celsius(math.inf) is None
    assert coord._validated_celsius("abc") is None
    assert coord._validated_celsius(21.0) == 21.0


def test_device_temp_skips_invalid_first_device(hass, mock_config_entry):
    """m1: a first device reporting nan does not mask a valid second device."""

    def states_get(entity_id):
        state = MagicMock()
        if entity_id == "climate.one":
            state.attributes = {"current_temperature": math.nan}
        elif entity_id == "climate.two":
            state.attributes = {"current_temperature": 19.0}
        else:
            return None
        state.state = "heat"
        return state

    coord = _coordinator_with_states(hass, mock_config_entry, states_get)
    room = {"devices": [{"entity_id": "climate.one", "type": "ac"}, {"entity_id": "climate.two", "type": "ac"}]}
    assert coord._read_device_temp(room) == 19.0


@pytest.mark.asyncio
async def test_implausible_device_limit_does_not_break_the_cycle(hass, mock_config_entry):
    """B3: a device max_temp far out of range is ignored, not turned into a setpoint."""
    attrs = {
        "hvac_action": "heating",
        "current_temperature": 18.0,
        "temperature": 21.0,
        "min_temp": math.nan,
        "max_temp": 500,
        "hvac_modes": ["off", "heat"],
    }

    def states_get(entity_id):
        base = make_mock_states_get(
            temp="18.0",
            humidity="55.0",
            outdoor_temp="5.0",
            extra={"climate.living_room": ("heat", attrs)},
        )
        return base(entity_id)

    coord = _coordinator_with_states(hass, mock_config_entry, states_get)
    result = await coord._async_update_data()
    room = result["rooms"]["living_room_abc12345"]

    assert room["mode"] in ("heating", "idle")
    setpoints = [
        call.args[2].get("temperature")
        for call in hass.services.async_call.call_args_list
        if call.args and call.args[0] == "climate" and call.args[1] == "set_temperature"
    ]
    assert all(value is None or value <= 35 for value in setpoints)


# ---------------------------------------------------------------------------
# m5 — the EKF never receives a non-finite value
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ekf_skips_non_finite_training_inputs(hass, mock_config_entry):
    coord = _coordinator_with_states(hass, mock_config_entry, make_mock_states_get(temp=None))
    coord.outdoor_temp_effective = 5.0

    with (
        patch.object(coord._ekf_training, "process") as process,
        patch.object(coord._ekf_training, "clear") as clear,
    ):
        await coord._observe_and_train(
            area_id="living_room_abc12345",
            room=SAMPLE_ROOM,
            settings={},
            current_temp_raw=20.0,
            mode=MODE_IDLE,
            power_fraction=0.0,
            window_open=False,
            raw_open=False,
            q_residual=math.nan,
            shading_factor=math.nan,
            q_occupancy=0.0,
            has_external_sensor=True,
            heat_source_plan=None,
            climate_active=True,
        )

    process.assert_not_called()
    clear.assert_called_once()
