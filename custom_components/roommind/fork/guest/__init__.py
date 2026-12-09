"""Adaptateur mode invite du fork RoomMind.

Le mode invite est global (``switch.roommind_guest_mode``). Tant qu'il est
actif, chaque piece listee dans ``guest_rooms`` suit son planning invite
(``guest_schedules``) au lieu de son planning amont : la presence du foyer et
les detecteurs « piece vide » sont ignores, et aucun ajustement par reveil ne
s'applique. Une consigne manuelle (override) garde la priorite (A14).

Les copies en memoire de piece et de reglages sont ajustees ici (H2) : la
facade leur passe deja une copie, donc rien n'est ecrit dans le store amont.
Une date de fin atteinte eteint le mode invite d'elle-meme ; l'etat est
persiste a part de la configuration, qui reste intacte.

Ce module ne fait rien tant que rien n'est configure (A8) et toute erreur
retombe sur le comportement amont (S14).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from ...const import DOMAIN
from ..store import (
    FORK_DATA_KEY,
    PENDING_ENTITIES_KEY,
    SIGNAL_FORK_UPDATED,
    SIGNAL_GUEST_UPDATED,
    ForkStore,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from ...coordinator import RoomMindCoordinator

_LOGGER = logging.getLogger(__name__)

#: Marque une copie de piece ajustee par le mode invite, pour que H3/H4
#: n'appliquent pas le reveil a cette piece (A14).
GUEST_ROOM_MARKER = "_fork_guest_room"

#: Nom et unique_id de l'interrupteur global (A7, H5).
GUEST_MODE_NAME = "Guest Mode"
GUEST_MODE_UNIQUE_ID = "roommindfork_guest_mode"
GUEST_MODE_ENTITY_ID = "switch.roommind_guest_mode"


def get_guest_store(hass: HomeAssistant) -> ForkStore | None:
    """Store du fork s'il est demarre, sinon ``None``."""
    store = hass.data.get(DOMAIN, {}).get(FORK_DATA_KEY)
    return store if isinstance(store, ForkStore) else None


def _local_date(now: datetime | None) -> date:
    """Date locale HA, heure fournie ou ``dt_util.now`` (A16)."""
    current = dt_util.now() if now is None else now
    if current.tzinfo is not None:
        current = dt_util.as_local(current)
    return current.date()


def _end_date_reached(end_date: str | None, now: datetime | None) -> bool:
    """Vrai le lendemain de la date de fin (jour de fin inclus) (A14).

    Les invites partent le jour de ``end_date`` : la chambre reste chauffee
    ce jour-la et le mode s'eteint a 00:00 le lendemain.
    """
    if not end_date:
        return False
    try:
        parsed = date.fromisoformat(end_date)
    except ValueError:  # pragma: no cover - le store valide deja la date
        return False
    return _local_date(now) > parsed


def is_guest_room(room: dict) -> bool:
    """Vrai si la copie de piece a ete ajustee par le mode invite."""
    return bool(room.get(GUEST_ROOM_MARKER))


async def _async_end_mode_if_due(store: ForkStore, guest: dict, now: datetime | None) -> bool:
    """Eteint le mode invite le lendemain de sa date de fin. Renvoie l'etat actif."""
    active = store.is_guest_mode_active()
    if active and _end_date_reached(guest.get("end_date"), now):
        await store.async_set_guest_mode_active(False)
        return False
    return active


async def async_reconcile_entities(hass: HomeAssistant) -> None:
    """Ajoute ou retire l'interrupteur invite selon la configuration.

    Il existe des que le fork est configure (reveil ou chambres d'amis) : le
    panneau affiche alors la pastille invite. Une configuration entierement
    vide le retire du registre, sans recharger l'integration.
    """
    store = get_guest_store(hass)
    if store is None:
        return
    registry = er.async_get(hass)
    pending: set[str] = hass.data.setdefault(DOMAIN, {}).setdefault(PENDING_ENTITIES_KEY, set())
    existing = registry.async_get_entity_id("switch", DOMAIN, GUEST_MODE_UNIQUE_ID)
    if existing is not None:
        pending.discard(GUEST_MODE_UNIQUE_ID)
    if not store.is_configured():
        if existing is not None:
            registry.async_remove(existing)
        pending.discard(GUEST_MODE_UNIQUE_ID)
        return
    add_entities = hass.data.get(DOMAIN, {}).get("fork_entity_callbacks", {}).get("switch")
    if add_entities is None or existing is not None or GUEST_MODE_UNIQUE_ID in pending:
        return
    pending.add(GUEST_MODE_UNIQUE_ID)
    coordinator = hass.data.get(DOMAIN, {}).get("coordinator")
    add_entities([RoomMindGuestModeSwitch(coordinator, store)])


async def async_start(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Demarre le sous-systeme invite (H1) et suit les changements de config.

    L'interrupteur vient de H5 ; le signal de configuration l'ajoute ou le
    retire ensuite sans rechargement.
    """
    return cast(
        "Callable[[], None]",
        async_dispatcher_connect(hass, SIGNAL_FORK_UPDATED, partial(async_reconcile_entities, hass)),
    )


async def async_adjust_room(
    hass: HomeAssistant,
    room: dict,
    settings: dict,
    *,
    now: datetime | None = None,
) -> tuple[dict, dict]:
    """Ajuste des copies en memoire de la piece et des reglages (H2).

    Pour une chambre d'amis pendant le mode invite : planning invite a la place
    du planning amont, presence du foyer et detection « piece vide » ignorees,
    vacances neutralisees pour cette piece. Tout le reste est inchange et aucun
    des objets recus n'est partage avec le store amont.
    """
    store = get_guest_store(hass)
    if store is None:
        return room, settings
    guest = store.get_guest()
    active = await _async_end_mode_if_due(store, guest, now)
    if not active:
        return room, settings

    area_id = room.get("area_id")
    if not area_id or area_id not in guest["guest_rooms"]:
        return room, settings

    schedule_entity = guest["guest_schedules"].get(area_id)
    if not schedule_entity:
        # Configuration incomplete : comportement amont plutot qu'une piece
        # sans planning (S14).
        return room, settings

    room["schedules"] = [{"entity_id": schedule_entity}]
    room["schedule_selector_entity"] = ""
    room["ignore_presence"] = True
    room["occupancy_eco_enabled"] = False
    room[GUEST_ROOM_MARKER] = True
    # Le mode vacances ne s'applique pas aux chambres d'amis (A14, critere 9).
    settings["vacation_until"] = None
    return room, settings


class RoomMindGuestModeSwitch(CoordinatorEntity, SwitchEntity):
    """Interrupteur global du mode invite (A14, H5).

    Meme niveau d'acces que l'interrupteur vacances : ecriture reservee aux
    admins, etat visible par tous (S21, ADR-019). L'etat est restaure au
    redemarrage par le store du fork.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: RoomMindCoordinator, store: ForkStore) -> None:
        super().__init__(coordinator)
        self._store = store
        self._attr_unique_id = GUEST_MODE_UNIQUE_ID
        self._attr_name = GUEST_MODE_NAME
        self._attr_icon = "mdi:account-multiple-check"
        self.entity_id = GUEST_MODE_ENTITY_ID

    async def async_added_to_hass(self) -> None:
        """Se rafraichit quand la configuration invite change (config/set)."""
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_GUEST_UPDATED, self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        """Vrai si le mode invite est actif."""
        return self._store.is_guest_mode_active()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Chambres d'amis et date de fin, lisibles par tous.

        Le panneau affiche la pastille invite aux non-admins. Aucun planning
        ni donnee de personne n'est expose (S20).
        """
        guest = self._store.get_guest()
        return {
            "guest_rooms": list(guest["guest_rooms"]),
            "end_date": guest["end_date"],
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Active le mode invite."""
        from ...switch import _async_require_admin_for_user  # noqa: PLC0415 - reuse the upstream check

        await _async_require_admin_for_user(self.coordinator.hass, self._context)
        await self._store.async_set_guest_mode_active(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Desactive le mode invite sans toucher a sa configuration."""
        from ...switch import _async_require_admin_for_user  # noqa: PLC0415 - reuse the upstream check

        await _async_require_admin_for_user(self.coordinator.hass, self._context)
        await self._store.async_set_guest_mode_active(False)
        await self.coordinator.async_request_refresh()


async def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Ajoute l'interrupteur invite (H5).

    Rien tant que le fork n'est pas configure : la liste d'entites reste
    identique a l'amont (A8). L'interrupteur apparait des la premiere fonction
    du fork configuree (reveil inclus), meme sans chambre d'amis.
    """
    store = get_guest_store(hass)
    if store is None or not store.is_configured():
        return None
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return None
    async_add_entities([RoomMindGuestModeSwitch(coordinator, store)])
    return None
