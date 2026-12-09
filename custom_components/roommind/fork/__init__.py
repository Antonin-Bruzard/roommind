"""Facade du fork RoomMind.

Seul module du fork importe par le code amont (regle A2). Il regroupe le
durcissement des entrees numeriques (S18) sans importer Home Assistant : les
etats HA lui sont passes en argument.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ..const import DOMAIN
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

_LOGGER = logging.getLogger(__name__)

#: Adaptateurs par plateforme pour H5 (A15).
_ENTITY_ADAPTERS = {"sensor": "wake", "switch": "guest"}

#: Cle de ``hass.data[DOMAIN]`` ou sont gardes les callbacks ``async_add_entities``.
ENTITY_CALLBACKS_KEY = "fork_entity_callbacks"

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
# logique amont quand la fonction est desactivee (S14). Tout appel est protege :
# une erreur du fork renvoie l'entree amont inchangee.


def _log_fork_failure(message: str) -> None:
    """Journal neutre : jamais de personne, d'heure ni d'entity_id (S9)."""
    _LOGGER.warning(message)


def _fork_is_configured(hass: HomeAssistant) -> bool:
    """Vrai si le store du fork porte au moins une fonction configuree.

    Court-circuit avant toute copie : sans configuration, l'amont garde ses
    objets d'origine (A8, n1).
    """
    from ..const import DOMAIN
    from .store import FORK_DATA_KEY

    store = hass.data.get(DOMAIN, {}).get(FORK_DATA_KEY)
    return store is not None and bool(store.is_configured())


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Demarre la facade (H1) et renvoie l'arret a brancher sur ``async_on_unload``."""
    from ..const import DOMAIN
    from .guest import async_start as guest_start
    from .store import FORK_DATA_KEY, ForkStore
    from .wake import async_start as wake_start
    from .websocket import async_register_fork_websocket_commands, get_fork_store

    domain_data = hass.data.setdefault(DOMAIN, {})
    try:
        if get_fork_store(hass) is None:
            store = ForkStore(hass)
            await store.async_load()
            domain_data[FORK_DATA_KEY] = store
    except Exception:  # noqa: BLE001 - a broken fork file must not break RoomMind
        _log_fork_failure("Fork configuration unavailable; RoomMind runs with upstream behaviour")
        from .store import PENDING_ENTITIES_KEY

        domain_data.pop(FORK_DATA_KEY, None)
        domain_data.pop(ENTITY_CALLBACKS_KEY, None)
        domain_data.pop(PENDING_ENTITIES_KEY, None)

    if not domain_data.get("fork_ws_registered"):
        try:
            async_register_fork_websocket_commands(hass)
        except Exception:  # noqa: BLE001 - registration is not worth failing setup
            _log_fork_failure("Fork commands could not be registered")
        domain_data["fork_ws_registered"] = True

    unloaders: list[Callable[[], None]] = []
    for starter in (wake_start, guest_start):
        try:
            unload = await starter(hass, entry)
        except Exception:  # noqa: BLE001 - one subsystem must not stop the other
            _log_fork_failure("Fork subsystem failed to start; continuing without it")
            continue
        if callable(unload):
            unloaders.append(unload)

    def _unload() -> None:
        for unload in reversed(unloaders):
            try:
                unload()
            except Exception:  # noqa: BLE001 - unload is best effort
                _LOGGER.debug("Fork subsystem unload failed", exc_info=True)
        from .store import PENDING_ENTITIES_KEY

        domain_data.pop(FORK_DATA_KEY, None)
        domain_data.pop(ENTITY_CALLBACKS_KEY, None)
        domain_data.pop(PENDING_ENTITIES_KEY, None)

    return _unload


async def async_adjust_room(
    hass: HomeAssistant,
    room: dict,
    settings: dict,
    *,
    now: datetime | None = None,
) -> tuple[dict, dict]:
    """Ajuste des copies en memoire de la piece et des reglages (H2).

    L'adaptateur recoit des copies : il ne peut pas muter les objets partages
    avec le reste du cycle amont. Une erreur renvoie l'entree inchangee (A8,
    S14).
    """
    if not _fork_is_configured(hass):
        return room, settings
    try:
        from .guest import async_adjust_room as guest_adjust_room

        return await guest_adjust_room(hass, copy.deepcopy(room), copy.deepcopy(settings), now=now)
    except Exception:  # noqa: BLE001 - fork failure falls back to upstream behaviour
        _log_fork_failure("Fork room adjustment failed; using the upstream room")
        return room, settings


async def async_adjust_schedule_blocks(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    *,
    now: datetime | None = None,
) -> dict | None:
    """Ajuste les blocs de planning (reveil) (H3).

    L'adaptateur recoit une copie : le cache de blocs amont (lu par les
    diagnostics, S20) n'est jamais mute en place.
    """
    if not _fork_is_configured(hass):
        return schedule_blocks
    try:
        from .guest import is_guest_room

        # Une chambre d'amis suit son planning invite sans ajustement par
        # reveil, meme si un reveil y est configure (A14).
        if is_guest_room(room):
            return schedule_blocks
        from .wake import async_adjust_schedule_blocks as wake_adjust_schedule_blocks

        return await wake_adjust_schedule_blocks(hass, room, copy.deepcopy(schedule_blocks), now=now)
    except Exception:  # noqa: BLE001 - fork failure falls back to upstream behaviour
        _log_fork_failure("Fork schedule adjustment failed; using the upstream schedule")
        return schedule_blocks


def resolve_schedule_block_state(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    state_unavailable: bool,
    state_on: bool,
    *,
    now: datetime | None = None,
) -> tuple[bool, bool]:
    """Deduit l'on/off des blocs ajustes (H4). No-op tant que non configure."""
    if not _fork_is_configured(hass):
        return state_unavailable, state_on
    try:
        from .guest import is_guest_room

        # Le planning invite n'est pas ajuste par le reveil : garder l'on/off
        # tel que lu sur l'entite planning (A14).
        if is_guest_room(room):
            return state_unavailable, state_on
        from .wake import resolve_schedule_block_state as wake_resolve_block_state

        return wake_resolve_block_state(hass, room, schedule_blocks, state_unavailable, state_on, now=now)
    except Exception:  # noqa: BLE001 - fork failure falls back to upstream behaviour
        _log_fork_failure("Fork block state failed; using the upstream schedule state")
        return state_unavailable, state_on


async def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    platform: str,
) -> None:
    """Ajoute les entites du fork pour une plateforme (H5).

    No-op tant que rien n'est configure : la liste d'entites reste identique a
    l'amont (A8). Chaque plateforme a son adaptateur dedie.
    """
    adapter_name = _ENTITY_ADAPTERS.get(platform)
    if adapter_name is None:
        return None
    # Le callback est garde des le demarrage pour qu'une configuration ajoutee
    # plus tard (config/set) puisse creer ses entites sans rechargement (H5).
    hass.data.setdefault(DOMAIN, {}).setdefault(ENTITY_CALLBACKS_KEY, {})[platform] = async_add_entities
    if not _fork_is_configured(hass):
        return None
    try:
        if adapter_name == "wake":
            from .wake import async_setup_entities as wake_setup_entities

            await wake_setup_entities(hass, entry, async_add_entities)
        else:
            from .guest import async_setup_entities as guest_setup_entities

            await guest_setup_entities(hass, entry, async_add_entities)
    except Exception:  # noqa: BLE001 - fork failure leaves the upstream entity list
        _log_fork_failure("Fork entities could not be set up; keeping the upstream entities")
    return None
