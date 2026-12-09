"""Validation des valeurs de capteurs avant usage.

Durcissement des entrées (S18) : une valeur numerique doit etre finie et dans
des bornes plausibles. Pour la temperature de piece uniquement, une lecture
trop ancienne est aussi refusee.

Fraicheur : la sonde de temperature d'une piece doit rapporter au moins toutes
les 4 h (``DEFAULT_MAX_AGE_SECONDS``). Le delai est volontairement large : sur
certaines integrations ``last_reported`` n'avance qu'a un changement de valeur,
et une piece ne doit pas passer en repli sur une valeur stable. La fraicheur ne
s'applique pas a la temperature exterieure, a l'humidite, au CO2 ni aux COV.
Les fonctions de ce module sont pures : aucun import Home Assistant.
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
#: Age maximal d'une lecture de temperature de piece avant repli : 4 h.
DEFAULT_MAX_AGE_SECONDS = 4 * 60 * 60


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
    max_age_seconds: float | None = None,
) -> SensorReading:
    """Valide une valeur numerique et, si demande, sa fraicheur.

    ``max_age_seconds`` vaut ``None`` par defaut : aucune contrainte de
    fraicheur. Seule la temperature de piece passe un age maximal.
    """
    reading = validate_value(value, minimum=minimum, maximum=maximum)
    if reading.value is None:
        return reading
    if max_age_seconds is None:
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


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _finite_number_list(value: Any, *, minimum: int, maximum: int) -> bool:
    return isinstance(value, list) and minimum <= len(value) <= maximum and all(_finite_number(item) for item in value)


def thermal_entry_is_valid(entry: Any) -> bool:
    """Valide le schema des donnees apprises d'une piece avant de les recharger.

    Une valeur non finie peut revenir du stockage sous forme de ``null`` ; on
    l'ecarte comme tout autre type inattendu. Les champs optionnels peuvent etre
    absents ou ``None`` (``last_update_at``, ``residual_tau``).
    """
    if not isinstance(entry, dict):
        return False
    x = entry.get("x")
    if x is not None and not _finite_number_list(x, minimum=5, maximum=7):
        return False
    p = entry.get("P")
    if p is not None:
        if not isinstance(p, list) or not 5 <= len(p) <= 7:
            return False
        if any(not isinstance(row, list) or len(row) != len(p) for row in p):
            return False
        if not all(_finite_number(value) for row in p for value in row):
            return False
    beta_f = entry.get("beta_f")
    if beta_f is not None:
        if not isinstance(beta_f, dict):
            return False
        if not _finite_number(beta_f.get("x")):
            return False
        if not _finite_number_list(beta_f.get("P"), minimum=7, maximum=7):
            return False
    for key in (
        "n_updates",
        "n_heating",
        "n_cooling",
        "n_idle",
        "k_window",
        "k_window_n",
        "residual_scale",
        "residual_scale_n",
        "residual_tau_n",
    ):
        if key in entry and not _finite_number(entry[key]):
            return False
    for key in ("last_update_at", "residual_tau"):
        if entry.get(key) is not None and not _finite_number(entry[key]):
            return False
    if "ekf_version" in entry and not isinstance(entry["ekf_version"], int):
        return False
    if "initialized" in entry and not isinstance(entry["initialized"], bool):
        return False
    if "last_mode" in entry and entry["last_mode"] is not None and not isinstance(entry["last_mode"], str):
        return False
    modes = entry.get("applicable_modes")
    if modes is not None and (not isinstance(modes, list) or not all(isinstance(m, str) for m in modes)):
        return False
    history = entry.get("confidence_history")
    if history is not None:
        if not isinstance(history, list):
            return False
        for item in history:
            if not isinstance(item, list) or len(item) < 4:
                return False
            if not isinstance(item[0], str) or not _finite_number(item[1]):
                return False
            if not isinstance(item[2], int) or not isinstance(item[3], bool):
                return False
            if len(item) >= 5 and item[4] is not None and not _finite_number(item[4]):
                return False
            if len(item) >= 6 and not isinstance(item[5], int):
                return False
    error = entry.get("forecast_error")
    if error is not None:
        if not isinstance(error, dict):
            return False
        if error.get("day") is not None and not isinstance(error.get("day"), str):
            return False
        if not _finite_number(error.get("sum")) or not isinstance(error.get("n"), int):
            return False
    return True
