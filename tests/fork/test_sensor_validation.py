"""Validation des valeurs de capteurs (S18) : tests unitaires de la logique pure."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from custom_components.roommind.fork import (
    SENSOR_INVALID,
    SENSOR_STALE,
    SensorReading,
    sanitize_thermal_data,
    thermal_entry_is_valid,
    validate_cloud_coverage,
    validate_parsed_reading,
    validate_temperature_celsius,
)
from custom_components.roommind.fork.logic.sensor_validation import (
    DEFAULT_MAX_AGE_SECONDS,
    contains_non_finite,
    is_stale,
    validate_reading,
    validate_value,
)
from custom_components.roommind.fork.logic.sensor_validation import (
    SensorReading as LogicReading,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# validate_value
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_is_invalid(value):
    assert validate_value(value) == LogicReading(None, SENSOR_INVALID)


def test_none_is_missing_not_invalid():
    assert validate_value(None) == LogicReading(None)


@pytest.mark.parametrize("value", [True, False, "12.5", [1.0]], ids=["true", "false", "text", "list"])
def test_non_number_is_invalid(value):
    assert validate_value(value) == LogicReading(None, SENSOR_INVALID)


def test_int_is_accepted_as_float():
    assert validate_value(21) == LogicReading(21.0)


def test_value_below_minimum_is_invalid():
    assert validate_value(-31.0, minimum=-30.0) == LogicReading(None, SENSOR_INVALID)


def test_value_above_maximum_is_invalid():
    assert validate_value(61.0, maximum=60.0) == LogicReading(None, SENSOR_INVALID)


def test_value_on_bounds_is_accepted():
    assert validate_value(-30.0, minimum=-30.0).value == -30.0
    assert validate_value(60.0, maximum=60.0).value == 60.0


# ---------------------------------------------------------------------------
# is_stale
# ---------------------------------------------------------------------------


def test_recent_last_reported_is_fresh():
    assert not is_stale(last_reported=NOW - timedelta(minutes=5), last_updated=None, now=NOW)


def test_old_last_reported_is_stale():
    assert is_stale(last_reported=NOW - timedelta(seconds=DEFAULT_MAX_AGE_SECONDS + 1), last_updated=None, now=NOW)


def test_last_updated_is_used_when_last_reported_missing():
    assert is_stale(last_reported=None, last_updated=NOW - timedelta(hours=5), now=NOW)


def test_last_reported_wins_over_last_updated():
    assert not is_stale(last_reported=NOW - timedelta(minutes=1), last_updated=NOW - timedelta(hours=2), now=NOW)


def test_naive_timestamp_is_treated_as_utc():
    naive = NOW.replace(tzinfo=None) - timedelta(hours=5)
    assert is_stale(last_reported=naive, last_updated=None, now=NOW)


@pytest.mark.parametrize("timestamp", [None, "2026-01-01", 1234])
def test_unknown_timestamp_type_is_not_stale(timestamp):
    assert not is_stale(last_reported=timestamp, last_updated=None, now=NOW)


# ---------------------------------------------------------------------------
# validate_reading
# ---------------------------------------------------------------------------


def test_reading_rejects_stale_even_if_finite():
    assert validate_reading(
        21.0,
        last_reported=NOW - timedelta(hours=5),
        last_updated=None,
        now=NOW,
        max_age_seconds=DEFAULT_MAX_AGE_SECONDS,
    ) == LogicReading(None, SENSOR_STALE)


def test_reading_returns_value_when_fresh_and_finite():
    assert validate_reading(
        21.0,
        minimum=-30.0,
        maximum=60.0,
        last_reported=NOW,
        last_updated=None,
        now=NOW,
        max_age_seconds=DEFAULT_MAX_AGE_SECONDS,
    ) == LogicReading(21.0)


def test_reading_without_freshness_ignores_old_timestamp():
    assert validate_reading(21.0, last_reported=NOW - timedelta(days=3), last_updated=None, now=NOW) == LogicReading(
        21.0
    )


def test_invalid_wins_over_stale():
    assert validate_reading(
        math.nan, last_reported=NOW - timedelta(hours=2), last_updated=None, now=NOW
    ) == LogicReading(None, SENSOR_INVALID)


# ---------------------------------------------------------------------------
# contains_non_finite / sanitize_thermal_data
# ---------------------------------------------------------------------------


def test_contains_non_finite_walks_nested_structures():
    assert contains_non_finite({"x": [1.0, {"y": math.inf}]})
    assert not contains_non_finite({"x": [1.0, {"y": 2.0}], "s": "ok", "b": True, "n": 3})


def test_sanitize_keeps_healthy_rooms_and_drops_corrupted_ones():
    data = {
        "room_a": {"x": [1.0, 2.0], "P": [[1.0]]},
        "room_b": {"x": [math.nan, 2.0]},
        "room_c": "not-a-dict",
        "room_d": {"x": [math.inf]},
    }
    clean, dropped = sanitize_thermal_data(data)
    assert set(clean) == {"room_a"}
    assert set(dropped) == {"room_b", "room_c", "room_d"}


def test_sanitize_handles_non_dict_input():
    assert sanitize_thermal_data(None) == ({}, [])


# ---------------------------------------------------------------------------
# facade
# ---------------------------------------------------------------------------


def _state(value: str, *, reported=NOW, attributes: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(state=value, last_reported=reported, last_updated=reported, attributes=attributes or {})


def test_parsed_reading_rejects_nan():
    assert validate_parsed_reading(_state("nan"), math.nan, "temperature", now=NOW) == SensorReading(
        None, SENSOR_INVALID
    )


def test_parsed_reading_applies_humidity_bounds():
    assert validate_parsed_reading(_state("150"), 150.0, "humidity", now=NOW) == SensorReading(None, SENSOR_INVALID)
    assert validate_parsed_reading(_state("55"), 55.0, "humidity", now=NOW) == SensorReading(55.0)


def test_parsed_reading_rejects_stale_reading():
    stale_state = _state("18.0", reported=NOW - timedelta(hours=5))
    assert validate_parsed_reading(
        stale_state, 18.0, "temperature", now=NOW, max_age_seconds=DEFAULT_MAX_AGE_SECONDS
    ) == SensorReading(None, SENSOR_STALE)


def test_parsed_reading_no_freshness_by_default():
    old_state = _state("55", reported=NOW - timedelta(days=2))
    assert validate_parsed_reading(old_state, 55.0, "humidity", now=NOW) == SensorReading(55.0)


def test_temperature_celsius_bounds():
    assert validate_temperature_celsius(21.0) == SensorReading(21.0)
    assert validate_temperature_celsius(90.0) == SensorReading(None, SENSOR_INVALID)
    assert validate_temperature_celsius(-40.0) == SensorReading(None, SENSOR_INVALID)
    assert validate_temperature_celsius(math.inf) == SensorReading(None, SENSOR_INVALID)
    assert validate_temperature_celsius(None) == SensorReading(None)


def test_cloud_coverage_validation():
    assert validate_cloud_coverage(50) == 50.0
    assert validate_cloud_coverage(0) == 0.0
    assert validate_cloud_coverage(100) == 100.0
    for bad in (math.nan, math.inf, -1, 101, "fort", None, True):
        assert validate_cloud_coverage(bad) is None


def _valid_entry() -> dict:
    from custom_components.roommind.control.thermal_model import ThermalEKF

    return ThermalEKF().to_dict()


def test_thermal_entry_valid_for_a_fresh_model():
    assert thermal_entry_is_valid(_valid_entry())


def test_thermal_entry_rejects_non_finite_and_wrong_shapes():
    for entry in (
        [],
        {"x": [None, 0.5, 1.0, 1.0, 1.0, 1.0, 1.0]},
        {"x": [1, 2, 3, 4, 5], "P": [1, 2, 3, 4, 5]},
        {"P": [[1.0, 2.0], [3.0]]},
        {"beta_f": {"x": math.nan, "P": [0.0] * 7}},
        {"k_window": "5"},
        {"last_update_at": "yesterday"},
        {"initialized": 1},
        {"applicable_modes": [1, 2]},
        {"confidence_history": [["2026-01-01", math.inf, 1, True]]},
        {"forecast_error": {"day": "2026-01-01", "sum": "x", "n": 1}},
    ):
        assert not thermal_entry_is_valid(entry), entry


def test_thermal_entry_accepts_optional_none_fields():
    entry = _valid_entry()
    entry["last_update_at"] = None
    entry["residual_tau"] = None
    entry["forecast_error"] = {"day": None, "sum": 0.0, "n": 0}
    assert thermal_entry_is_valid(entry)
