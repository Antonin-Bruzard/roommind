"""Adaptateur reveil du fork RoomMind (A9, A10).

Lit les sources de reveil des personnes choisies, retient le reveil du jour et
decale le premier creneau confort du matin. Toute erreur ou tout etat
inutilisable laisse le planning amont inchange (S14). Aucune heure, personne
ni ``entity_id`` de personne n'est journalisee (S9).

H3/H4 ne mutent jamais les objets recus : la facade passe une copie et le cache
de blocs amont reste la reference lue par les diagnostics (S20).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util

from ...const import DOMAIN
from ...utils.schedule_utils import find_active_block
from ..logic.wake import (
    ACTION_NONE,
    WakeDecision,
    apply_decision_to_schedule,
    decide_room_wake,
    decision_matches_blocks,
    parse_wake_timestamp,
    select_person_wake,
    select_room_wake,
    source_wake_candidates,
    wake_window_minutes,
)
from ..store import PENDING_ENTITIES_KEY, SIGNAL_FORK_UPDATED
from ..websocket import get_fork_store

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from ..store import ForkStore

_UNAVAILABLE_STATES = ("unknown", "unavailable")


def _local_now(now: datetime | None) -> datetime:
    """Maintenant dans le fuseau local, ou ``now`` ramene dans ce fuseau."""
    if now is None:
        return cast(datetime, dt_util.now())
    if now.tzinfo is None:
        return cast(datetime, now.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE))
    return cast(datetime, dt_util.as_local(now))


def _source_candidates(hass: HomeAssistant, entity_id: str) -> list[datetime]:
    state = hass.states.get(entity_id)
    if state is None:
        return []
    raw = source_wake_candidates(getattr(state, "state", None), getattr(state, "attributes", None))
    return [cast(datetime, dt_util.as_local(value)) for value in raw]


def _person_present(hass: HomeAssistant, person_entity: str) -> bool:
    """Presence d'une personne : inconnu vaut present, comme l'amont (A9)."""
    state = hass.states.get(person_entity)
    if state is None:
        return True
    if state.state in _UNAVAILABLE_STATES:
        return True
    return bool(state.state == "home")


def _retained_wakeup(store: ForkStore, person_entity: str, now: datetime) -> datetime | None:
    parsed = parse_wake_timestamp(store.get_retained_wakeup(person_entity, now.date()))
    return None if parsed is None else cast(datetime, dt_util.as_local(parsed))


def _evaluate_room(
    hass: HomeAssistant,
    store: ForkStore,
    config: Mapping[str, Any],
    now: datetime,
) -> tuple[WakeDecision, list[tuple[str, datetime]]]:
    """Decision du matin d'une piece et reveils retenus a persister.

    Seules les personnes presentes comptent pour un reveil (A9). Tant que le
    reveil retenu est futur, les sources sont relues et remplacent le retenu si
    besoin ; il n'est reecrit que s'il change (A10). Les personnes absentes ne
    fournissent que leur reveil retenu, pour la regle de retour en eco au
    depart (ADR-021). Le calcul est commun a H3 et H4.
    """
    window_start, window_end = wake_window_minutes(config)
    person_wakes: list[datetime | None] = []
    absent_retained: list[datetime] = []
    to_remember: list[tuple[str, datetime]] = []
    for person in config.get("persons", []):
        person_entity = person["person_entity"]
        retained = _retained_wakeup(store, person_entity, now)
        if not _person_present(hass, person_entity):
            if retained is not None:
                absent_retained.append(retained)
            continue
        candidates: list[datetime] = []
        for source in person.get("sources", []):
            candidates.extend(_source_candidates(hass, source))
        selected = select_person_wake(
            candidates,
            retained=retained,
            now=now,
            window_start_minutes=window_start,
            window_end_minutes=window_end,
        )
        if selected is None:
            continue
        person_wakes.append(selected)
        if selected != retained:
            to_remember.append((person_entity, selected))
    decision = decide_room_wake(
        select_room_wake(person_wakes),
        absent_retained,
        now=now,
        window_start_minutes=window_start,
        window_end_minutes=window_end,
    )
    return decision, to_remember


async def _compute_room_decision(
    hass: HomeAssistant,
    store: ForkStore,
    config: Mapping[str, Any],
    now: datetime,
    *,
    remember: bool,
) -> WakeDecision:
    """Decision du matin, en memorisant les reveils retenus quand demande."""
    decision, to_remember = _evaluate_room(hass, store, config, now)
    if remember:
        for person_entity, wake in to_remember:
            await store.async_remember_wakeup(person_entity, now.date(), wake)
    return decision


def _wake_persons(store: ForkStore) -> list[str]:
    """Personnes distinctes des pieces de reveil configurees."""
    persons: list[str] = []
    seen: set[str] = set()
    for room in store.get_config().get("wake", {}).get("rooms", {}).values():
        for person in room.get("persons", []):
            person_entity = person.get("person_entity")
            if person_entity and person_entity not in seen:
                seen.add(person_entity)
                persons.append(person_entity)
    return persons


#: Prefixe des unique_id des capteurs de reveil (A7, A10).
WAKE_UNIQUE_ID_PREFIX = "roommindfork_wake_"


def _wake_unique_id(person_entity: str) -> str:
    return f"{WAKE_UNIQUE_ID_PREFIX}{person_entity.split('.', 1)[1]}"


async def async_reconcile_entities(hass: HomeAssistant) -> None:
    """Aligne les capteurs de reveil sur la configuration (config/set).

    L'existence et le retrait se font par ``unique_id`` : une entite renommee
    par l'utilisateur est conservee. Ajoute les personnes nouvelles via le
    callback H5 garde par la facade et retire du registre les capteurs des
    personnes disparues, sans recharger l'integration.
    """
    store = get_fork_store(hass)
    if store is None:
        return
    desired = {_wake_unique_id(person): person for person in _wake_persons(store)}
    registry = er.async_get(hass)
    pending: set[str] = hass.data.setdefault(DOMAIN, {}).setdefault(PENDING_ENTITIES_KEY, set())
    for unique_id in list(pending):
        if registry.async_get_entity_id("sensor", DOMAIN, unique_id) is not None:
            pending.discard(unique_id)
    for entry in list(registry.entities.values()):
        if (
            entry.domain == "sensor"
            and entry.platform == DOMAIN
            and (entry.unique_id or "").startswith(WAKE_UNIQUE_ID_PREFIX)
            and entry.unique_id not in desired
        ):
            registry.async_remove(entry.entity_id)
            pending.discard(entry.unique_id or "")
    add_entities = hass.data.get(DOMAIN, {}).get("fork_entity_callbacks", {}).get("sensor")
    if add_entities is None:
        return
    missing = [
        person
        for unique_id, person in desired.items()
        if unique_id not in pending and registry.async_get_entity_id("sensor", DOMAIN, unique_id) is None
    ]
    if not missing:
        return
    pending.update(_wake_unique_id(person) for person in missing)
    coordinator = hass.data.get(DOMAIN, {}).get("coordinator")
    add_entities([RoomMindWakeSensor(hass, coordinator, person) for person in missing])


async def async_start(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Demarre le sous-systeme reveil (H1) et suit les changements de config.

    Les entites viennent de H5 ; le signal de configuration les ajoute ou les
    retire ensuite sans rechargement.
    """
    return cast(
        "Callable[[], None]",
        async_dispatcher_connect(hass, SIGNAL_FORK_UPDATED, partial(async_reconcile_entities, hass)),
    )


async def async_adjust_schedule_blocks(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    *,
    now: datetime | None = None,
) -> dict | None:
    """Decale ou retire le premier creneau confort du matin selon la decision (H3)."""
    store = get_fork_store(hass)
    if store is None:
        return schedule_blocks
    config = store.get_wake_room(room.get("area_id", ""))
    if not config:
        return schedule_blocks
    local_now = _local_now(now)
    decision = await _compute_room_decision(hass, store, config, local_now, remember=True)
    if decision.action == ACTION_NONE or schedule_blocks is None:
        return schedule_blocks
    window_start, window_end = wake_window_minutes(config)
    return cast(
        "dict | None",
        apply_decision_to_schedule(
            decision,
            schedule_blocks,
            now=local_now,
            window_start_minutes=window_start,
            window_end_minutes=window_end,
            min_comfort_minutes=config.get("min_comfort_minutes", 60),
        ),
    )


def resolve_schedule_block_state(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    state_unavailable: bool,
    state_on: bool,
    *,
    now: datetime | None = None,
) -> tuple[bool, bool]:
    """Deduit l'on/off des blocs ajustes quand la decision y a ete appliquee (H4)."""
    store = get_fork_store(hass)
    if store is None or schedule_blocks is None:
        return state_unavailable, state_on
    config = store.get_wake_room(room.get("area_id", ""))
    if not config:
        return state_unavailable, state_on
    local_now = _local_now(now)
    decision, _ = _evaluate_room(hass, store, config, local_now)
    if decision.action == ACTION_NONE:
        return state_unavailable, state_on
    window_start, window_end = wake_window_minutes(config)
    if not decision_matches_blocks(
        decision,
        schedule_blocks,
        now=local_now,
        window_start_minutes=window_start,
        window_end_minutes=window_end,
    ):
        return state_unavailable, state_on
    active = find_active_block(schedule_blocks, local_now.timestamp())
    return False, active is not None


async def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Ajoute un capteur de reveil retenu par personne configuree (H5, A10).

    Les entites sont creees au demarrage de l'integration. Une configuration
    ajoutee ensuite demande un rechargement de RoomMind pour apparaitre.
    """
    store = get_fork_store(hass)
    if store is None:
        return
    persons = _wake_persons(store)
    if not persons:
        return
    coordinator = hass.data.get(DOMAIN, {}).get(getattr(entry, "entry_id", ""))
    async_add_entities([RoomMindWakeSensor(hass, coordinator, person) for person in persons])


class RoomMindWakeSensor(SensorEntity):
    """Capteur ``timestamp`` du reveil retenu du jour d'une personne (A10).

    La valeur vient du store du fork, pas de la source : elle survit au passage
    de la source a l'alarme suivante et au redemarrage de Home Assistant.
    """

    def __init__(self, hass: HomeAssistant, coordinator: Any, person_entity: str) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._person_entity = person_entity
        person_id = person_entity.split(".", 1)[1]
        self._attr_unique_id = f"roommindfork_wake_{person_id}"
        self._attr_name = f"RoomMind Wake {person_id}"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP
        self._attr_has_entity_name = False
        self.entity_id = f"sensor.roommind_wake_{person_id}"

    async def async_added_to_hass(self) -> None:
        if self._coordinator is not None and hasattr(self._coordinator, "async_add_listener"):
            self.async_on_remove(self._coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        store = get_fork_store(self._hass)
        if store is None:
            return None
        return _retained_wakeup(store, self._person_entity, _local_now(None))
