"""Commandes WebSocket du fork RoomMind.

Deux commandes, reservees aux admins (S6) : lecture et ecriture de la
configuration des ajouts. Les schemas sont stricts (S2) et chaque entite ou
piece referencee est verifiee avant enregistrement. Les erreurs renvoyees ne
contiennent aucune donnee personnelle (S9).
"""

from __future__ import annotations

import logging
from datetime import date
from typing import TYPE_CHECKING, cast

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from ..const import DOMAIN
from .store import (
    FORK_DATA_KEY,
    SECTION_GUEST,
    SECTION_WAKE,
    SIGNAL_FORK_UPDATED,
    SIGNAL_GUEST_UPDATED,
    ForkStore,
    validate_section,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

WS_CONFIG_GET = "roommind/fork/config/get"
WS_CONFIG_SET = "roommind/fork/config/set"

GET_SCHEMA = {vol.Required("type"): WS_CONFIG_GET}

SET_SCHEMA = {
    vol.Required("type"): WS_CONFIG_SET,
    vol.Required("section"): vol.In([SECTION_WAKE, SECTION_GUEST]),
    vol.Required("config"): dict,
}


def get_fork_store(hass: HomeAssistant) -> ForkStore | None:
    """Store du fork s'il est demarre, sinon ``None``."""
    return cast("ForkStore | None", hass.data.get(DOMAIN, {}).get(FORK_DATA_KEY))


def _area_exists(hass: HomeAssistant, area_id: str) -> bool:
    return ar.async_get(hass).async_get_area(area_id) is not None


def _is_roommind_room(hass: HomeAssistant, area_id: str) -> bool:
    """Vrai si la piece est deja configuree dans RoomMind."""
    store = hass.data.get(DOMAIN, {}).get("store")
    return store is not None and store.get_room(area_id) is not None


def _entity_exists(hass: HomeAssistant, entity_id: str) -> bool:
    return hass.states.get(entity_id) is not None


def _validate_wake_references(hass: HomeAssistant, config: dict) -> None:
    for area_id, room in config["rooms"].items():
        if not _area_exists(hass, area_id) or not _is_roommind_room(hass, area_id):
            raise vol.Invalid("unknown room")
        for person in room["persons"]:
            if not _entity_exists(hass, person["person_entity"]):
                raise vol.Invalid("unknown person")
            for source in person["sources"]:
                if not _entity_exists(hass, source):
                    raise vol.Invalid("unknown wake source")


def _validate_guest_references(hass: HomeAssistant, config: dict) -> None:
    for area_id in config["guest_rooms"]:
        if not _area_exists(hass, area_id) or not _is_roommind_room(hass, area_id):
            raise vol.Invalid("unknown room")
    end_date = config.get("end_date")
    if end_date is not None and date.fromisoformat(end_date) < dt_util.now().date():
        raise vol.Invalid("end date must not be in the past")
    for schedule_entity in config["guest_schedules"].values():
        if not _entity_exists(hass, schedule_entity):
            raise vol.Invalid("unknown schedule")


def validate_references(hass: HomeAssistant, section: str, config: dict) -> None:
    """Verifie que toutes les entites et pieces referencees existent."""
    if section == SECTION_WAKE:
        _validate_wake_references(hass, config)
    elif section == SECTION_GUEST:
        _validate_guest_references(hass, config)


@websocket_api.require_admin
@websocket_api.websocket_command(GET_SCHEMA)
@websocket_api.async_response
async def websocket_fork_config_get(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Renvoie la configuration du fork."""
    store = get_fork_store(hass)
    if store is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Fork is not running")
        return
    connection.send_result(msg["id"], store.get_config())


@websocket_api.require_admin
@websocket_api.websocket_command(SET_SCHEMA)
@websocket_api.async_response
async def websocket_fork_config_set(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Valide puis enregistre une section de la configuration du fork."""
    store = get_fork_store(hass)
    if store is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Fork is not running")
        return
    section = msg["section"]
    try:
        config = validate_section(section, msg["config"])
        validate_references(hass, section, config)
    except vol.Invalid:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Invalid fork configuration")
        return
    result = await store.async_set_section(section, config)
    if section == SECTION_GUEST:
        # L'interrupteur invite expose les chambres et la date de fin : il doit
        # refleter la nouvelle configuration tout de suite.
        async_dispatcher_send(hass, SIGNAL_GUEST_UPDATED)
    # Aligne les entites du fork (capteurs de reveil, interrupteur invite) sur
    # la nouvelle configuration sans recharger l'integration.
    async_dispatcher_send(hass, SIGNAL_FORK_UPDATED)
    connection.send_result(msg["id"], result)


def async_register_fork_websocket_commands(hass: HomeAssistant) -> None:
    """Enregistre les commandes du fork une seule fois."""
    websocket_api.async_register_command(hass, websocket_fork_config_get)
    websocket_api.async_register_command(hass, websocket_fork_config_set)
