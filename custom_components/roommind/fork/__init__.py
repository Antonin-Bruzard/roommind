"""Facade du fork RoomMind.

Seul module du fork importe par le code amont (regle A2). Il regroupe le
durcissement des entrees numeriques (S18) sans importer Home Assistant : les
etats HA lui sont passes en argument.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .logic.sensor_validation import (
    DEFAULT_MAX_AGE_SECONDS,
    DEFAULT_MAX_HUMIDITY,
    DEFAULT_MAX_TEMPERATURE_C,
    DEFAULT_MIN_HUMIDITY,
    DEFAULT_MIN_TEMPERATURE_C,
    SENSOR_INVALID,
    SENSOR_STALE,
    SensorReading,
    contains_non_finite,
    sanitize_thermal_data,
    thermal_entry_is_valid,
    validate_reading,
    validate_value,
)

__all__ = [
    "DEFAULT_MAX_AGE_SECONDS",
    "SENSOR_INVALID",
    "SENSOR_STALE",
    "SensorReading",
    "contains_non_finite",
    "sanitize_thermal_data",
    "thermal_entry_is_valid",
    "validate_cloud_coverage",
    "validate_parsed_reading",
    "validate_temperature_celsius",
]


def validate_parsed_reading(
    state: Any,
    value: float | None,
    value_name: str,
    *,
    now: datetime | None = None,
    max_age_seconds: float | None = None,
) -> SensorReading:
    """Valide une valeur deja extraite d'un etat HA.

    Rejette les nombres non finis et, pour l'humidite, les valeurs hors de
    ``[0, 100]``. La fraicheur n'est verifiee que si ``max_age_seconds`` est
    fourni (temperature de piece) ; ``last_reported`` fait foi, ``last_updated``
    sert de repli. La borne physique des temperatures depend de l'unite : elle
    est verifiee apres conversion en Celsius par
    :func:`validate_temperature_celsius`.
    """
    minimum: float | None = None
    maximum: float | None = None
    if "humidity" in value_name.lower():
        minimum, maximum = DEFAULT_MIN_HUMIDITY, DEFAULT_MAX_HUMIDITY
    return validate_reading(
        value,
        minimum=minimum,
        maximum=maximum,
        last_reported=getattr(state, "last_reported", None),
        last_updated=getattr(state, "last_updated", None),
        now=now,
        max_age_seconds=max_age_seconds,
    )


def validate_temperature_celsius(value: float | None) -> SensorReading:
    """Valide une temperature deja convertie en Celsius (bornes physiques)."""
    return validate_value(value, minimum=DEFAULT_MIN_TEMPERATURE_C, maximum=DEFAULT_MAX_TEMPERATURE_C)


def validate_cloud_coverage(value: Any) -> float | None:
    """Couverture nuageuse exploitable (0–100 %), sinon ``None``."""
    reading = validate_value(value, minimum=0.0, maximum=100.0)
    return reading.value
