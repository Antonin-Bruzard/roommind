"""Validation des valeurs de capteurs avant usage.

Durcissement des entrées (S18) : une valeur numerique doit etre finie et dans
des bornes plausibles, et sa lecture ne doit pas etre trop ancienne. Les
fonctions de ce module sont pures : aucun import Home Assistant.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

#: Raison neutre : la valeur lue n'est pas exploitable (non finie, hors bornes).
SENSOR_INVALID = "sensor_invalid"
#: Raison neutre : la derniere lecture est plus ancienne que l'age maximal.
SENSOR_STALE = "sensor_stale"

DEFAULT_MIN_TEMPERATURE_C = -30.0
DEFAULT_MAX_TEMPERATURE_C = 60.0
DEFAULT_MIN_HUMIDITY = 0.0
DEFAULT_MAX_HUMIDITY = 100.0
DEFAULT_MAX_AGE_SECONDS = 90 * 60


@dataclass(frozen=True)
class SensorReading:
    """Resultat d'une validation : valeur exploitable et raison d'un rejet."""

    value: float | None
    reason: str | None = None


def is_finite_number(value: Any) -> bool:
    """Vrai pour un nombre reel fini (jamais un booleen)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_value(value: Any, *, minimum: float | None = None, maximum: float | None = None) -> SensorReading:
    """Valide une valeur numerique : finie et dans ``[minimum, maximum]``."""
    if value is None:
        return SensorReading(None)
    if not is_finite_number(value):
        return SensorReading(None, SENSOR_INVALID)
    number = float(value)
    if minimum is not None and number < minimum:
        return SensorReading(None, SENSOR_INVALID)
    if maximum is not None and number > maximum:
        return SensorReading(None, SENSOR_INVALID)
    return SensorReading(number)


def _as_utc(timestamp: datetime) -> datetime:
    return timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=UTC)


def is_stale(
    *,
    last_reported: Any,
    last_updated: Any,
    now: datetime,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
) -> bool:
    """Vrai si la lecture est plus ancienne que ``max_age_seconds``.

    ``last_reported`` fait foi ; ``last_updated`` sert de repli. Un horodatage
    absent (ou d'un type inattendu) ne permet pas de conclure : pas de rejet.
    """
    timestamp = last_reported if isinstance(last_reported, datetime) else last_updated
    if not isinstance(timestamp, datetime):
        return False
    return (_as_utc(now) - _as_utc(timestamp)).total_seconds() > max_age_seconds


def validate_reading(
    value: Any,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    last_reported: Any = None,
    last_updated: Any = None,
    now: datetime | None = None,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
) -> SensorReading:
    """Valide une valeur numerique et sa fraicheur."""
    reading = validate_value(value, minimum=minimum, maximum=maximum)
    if reading.value is None:
        return reading
    if now is None:
        now = datetime.now(UTC)
    if is_stale(
        last_reported=last_reported,
        last_updated=last_updated,
        now=now,
        max_age_seconds=max_age_seconds,
    ):
        return SensorReading(None, SENSOR_STALE)
    return reading


def contains_non_finite(value: Any) -> bool:
    """Vrai si ``value`` contient un nombre non fini, a n'importe quelle profondeur."""
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, dict):
        return any(contains_non_finite(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(contains_non_finite(item) for item in value)
    return False


def sanitize_thermal_data(data: Any) -> tuple[dict, list[str]]:
    """Ecarte les pieces dont les donnees apprises contiennent un nombre non fini.

    Retourne les donnees saines et la liste des pieces ecartees (reinitialisees).
    Une piece conservee garde exactement ses valeurs ; les autres pieces ne sont
    pas touchees.
    """
    if not isinstance(data, dict):
        return {}, []
    clean: dict = {}
    dropped: list[str] = []
    for area_id, room_data in data.items():
        if isinstance(room_data, dict) and not contains_non_finite(room_data):
            clean[area_id] = room_data
        else:
            dropped.append(area_id)
    return clean, dropped
