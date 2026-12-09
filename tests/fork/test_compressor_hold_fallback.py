"""B5 : en repli sûr, une unité maintenue revient à sa consigne sans s'arrêter."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.roommind.const import MODE_HEATING, MODE_IDLE, TargetTemps
from custom_components.roommind.control.mpc_controller import MPCController
from custom_components.roommind.control.thermal_model import RoomModelManager
from tests.control.conftest import build_hass, make_room

AC = "climate.ac"
HELD = {AC}
COMFORT = TargetTemps(heat=21.0, cool=27.0)


def _state(hvac="heat", **attrs):
    state = MagicMock()
    state.state = hvac
    state.attributes = {
        "hvac_modes": ["heat_cool", "heat", "cool", "off"],
        "min_temp": 16.0,
        "max_temp": 30.0,
        "temperature": 29.5,
        "current_temperature": 21.0,
        **attrs,
    }
    return state


def _setup(state):
    hass = build_hass()
    hass.states.get = MagicMock(return_value=state)
    ctrl = MPCController(
        hass,
        make_room(thermostats=[], acs=[AC]),
        model_manager=RoomModelManager(),
        outdoor_temp=5.0,
        settings={},
        has_external_sensor=True,
    )
    return hass, ctrl


def _sent(hass):
    return [c[0][2] for c in hass.services.async_call.call_args_list if c[0][1] == "set_temperature"]


def _modes(hass):
    return [c[0][2] for c in hass.services.async_call.call_args_list if c[0][1] == "set_hvac_mode"]


async def _start_active(hass, ctrl):
    """An active heating cycle sends the boost setpoint (device does not echo it yet)."""
    state = hass.states.get(AC)
    shown = state.attributes.get("temperature")
    state.attributes["temperature"] = None
    try:
        await ctrl.async_apply(MODE_HEATING, COMFORT, power_fraction=1.0, current_temp=19.0)
    finally:
        state.attributes["temperature"] = shown


@pytest.mark.asyncio
async def test_held_unit_returns_to_target_when_temperature_is_invalid():
    hass, ctrl = _setup(_state())
    await _start_active(hass, ctrl)
    hass.services.async_call.reset_mock()

    # Safe fallback: no usable reading, the compressor min-run holds the unit.
    await ctrl.async_apply(MODE_IDLE, COMFORT, current_temp=None, compressor_forced_on=HELD, safe_fallback=True)

    sent = _sent(hass)
    assert sent, "the held unit should get its target setpoint back"
    assert sent[0]["temperature"] == 21.0, "not the boost setpoint"
    assert all(mode.get("hvac_mode") != "off" for mode in _modes(hass)), "the unit must not stop"
