"""Facade du fork RoomMind.

Seul module du fork importe par le code amont (regle A2). Il regroupe le
durcissement des entrees numeriques (S18) sans importer Home Assistant : les
etats HA lui sont passes en argument.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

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

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

FORK_DATA_KEY = "fork"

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


# ---------------------------------------------------------------------------
# Facade du sous-systeme reveil / invite
# ---------------------------------------------------------------------------
#
# Chaque point d'entree est un no-op tant que rien n'est configure (A8). Ils
# donnent aux ajouts un point d'accroche stable (H1-H5) sans toucher a la
# logique amont quand la fonction est desactivee (S14).


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Demarre la facade (H1) et renvoie l'arret a brancher sur ``async_on_unload``."""
    from ..const import DOMAIN
    from .store import ForkStore
    from .websocket import async_register_fork_websocket_commands, get_fork_store

    domain_data = hass.data.setdefault(DOMAIN, {})
    if get_fork_store(hass) is None:
        store = ForkStore(hass)
        await store.async_load()
        domain_data[FORK_DATA_KEY] = store
    if not domain_data.get("fork_ws_registered"):
        async_register_fork_websocket_commands(hass)
        domain_data["fork_ws_registered"] = True

    def _unload() -> None:
        domain_data.pop(FORK_DATA_KEY, None)

    return _unload


async def async_adjust_room(
    hass: HomeAssistant,
    room: dict,
    settings: dict,
    *,
    now: datetime | None = None,
) -> tuple[dict, dict]:
    """Ajuste des copies en memoire de la piece et des reglages (H2).

    No-op tant que rien n'est configure : les objets recus sont renvoyes tels
    quels, si bien que les consignes et les commandes restent celles de
    l'amont (A8).
    """
    return room, settings


async def async_adjust_schedule_blocks(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    *,
    now: datetime | None = None,
) -> dict | None:
    """Ajuste les blocs de planning (reveil) (H3). No-op tant que non configure."""
    return schedule_blocks


def resolve_schedule_block_state(
    room: dict,
    schedule_blocks: dict | None,
    state_unavailable: bool,
    state_on: bool,
) -> tuple[bool, bool]:
    """Deduit l'on/off des blocs ajustes (H4). No-op tant que non configure."""
    return state_unavailable, state_on


async def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    platform: str,
) -> None:
    """Ajoute les entites du fork pour une plateforme (H5).

    No-op tant que rien n'est configure : la liste d'entites reste identique a
    l'amont (A8).
    """
    return None
