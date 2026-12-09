"""Persistance du fork RoomMind (store HA ``roommind_fork``).

Store versionne separe du store amont (A1). Il porte la configuration du
reveil par piece, le mode invite et les reveils retenus (A9, A10, A14).

Toute la configuration est validee par des schemas ``voluptuous`` stricts :
cles inattendues, mauvais domaines d'entite et valeurs hors bornes sont
refuses. Les valeurs par defaut viennent de la grille (fenetre 04:00-11:00,
duree minimale 60 min).

Les sources de reveil sont restreintes au domaine ``sensor`` (capteur
``next_alarm`` de l'app compagnon, capteur Garmin Connect). Une personne doit
avoir au moins une source, sans doublon.
"""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, cast

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ..const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_KEY = f"{DOMAIN}_fork"
STORAGE_VERSION = 1

#: Cle de ``hass.data[DOMAIN]`` ou vit le store du fork.
FORK_DATA_KEY = "fork"

#: Cle de ``hass.data[DOMAIN]`` des entites ajoutees mais pas encore enregistrees.
PENDING_ENTITIES_KEY = "fork_pending_entities"

#: Signal emis quand la section ``guest`` change, pour rafraichir les entites.
SIGNAL_GUEST_UPDATED = f"{DOMAIN}_fork_guest_updated"

#: Signal emis apres toute ecriture de configuration du fork, pour aligner les
#: entites (ajout/retrait) sans recharger l'integration.
SIGNAL_FORK_UPDATED = f"{DOMAIN}_fork_updated"

SECTION_WAKE = "wake"
SECTION_GUEST = "guest"
#: Etat d'execution interne, jamais expose par les commandes de configuration.
SECTION_RUNTIME = "runtime"
SECTIONS = (SECTION_WAKE, SECTION_GUEST)

#: Fenetre du matin par defaut (A9).
DEFAULT_WINDOW_START = "04:00:00"
DEFAULT_WINDOW_END = "11:00:00"
#: Duree minimale de confort apres le reveil, en minutes (A9).
DEFAULT_MIN_COMFORT_MINUTES = 60

MIN_COMFORT_MINUTES = 15
MAX_COMFORT_MINUTES = 240
MAX_PERSONS_PER_ROOM = 20
MAX_SOURCES_PER_PERSON = 10
MAX_WAKE_ROOMS = 100
MAX_GUEST_ROOMS = 100
MAX_RETAINED_DAYS = 7

_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?\Z")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_AREA_ID_RE = re.compile(r"^[a-z0-9_]+\Z")


def _entity_id(domain: str) -> Callable[[Any], str]:
    """Valide un ``entity_id`` du domaine attendu (S2)."""
    pattern = re.compile(rf"^{re.escape(domain)}\.[a-z0-9_]+\Z")

    def _validate(value: Any) -> str:
        if not isinstance(value, str) or not pattern.match(value):
            raise vol.Invalid(f"expected a {domain} entity id")
        return value

    return _validate


def _area_id(value: Any) -> str:
    """Valide un ``area_id`` Home Assistant."""
    if not isinstance(value, str) or not _AREA_ID_RE.match(value):
        raise vol.Invalid("invalid area id")
    return value


def _time_of_day(value: Any) -> str:
    """Valide une heure locale ``HH:MM`` ou ``HH:MM:SS``."""
    if not isinstance(value, str) or not _TIME_RE.match(value):
        raise vol.Invalid("invalid time of day")
    return value


def _date_string(value: Any) -> str:
    """Valide une date ISO ``YYYY-MM-DD``."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise vol.Invalid("invalid date")
    try:
        date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid("invalid date") from err
    return value


def _timestamp(value: Any) -> str:
    """Valide un horodatage ISO avec fuseau et le normalise."""
    if not isinstance(value, str):
        raise vol.Invalid("invalid timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid("invalid timestamp") from err
    if parsed.tzinfo is None:
        raise vol.Invalid("timestamp must carry a timezone")
    return parsed.isoformat()


def _strict_bool(value: Any) -> bool:
    """Valide un booleen reel (ni entier, ni texte)."""
    if not isinstance(value, bool):
        raise vol.Invalid("expected a boolean")
    return value


def _strict_int(value: Any) -> int:
    """Valide un entier reel : ni booleen, ni texte, ni flottant, ni infini."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise vol.Invalid("expected an integer")
    return value


def _minutes(clock: str) -> int:
    """Minutes depuis minuit pour ``HH:MM`` ou ``HH:MM:SS``.

    Les secondes sont ignorees : la fenetre du matin s'exprime a la minute.
    """
    parts = clock.split(":")
    return int(parts[0]) * 60 + int(parts[1])


PERSON_ENTITY = _entity_id("person")
SENSOR_ENTITY = _entity_id("sensor")
SCHEDULE_ENTITY = _entity_id("schedule")


def _unique_sources(sources: list[str]) -> list[str]:
    if len(set(sources)) != len(sources):
        raise vol.Invalid("duplicate wake source")
    return sources


PERSON_SCHEMA = vol.Schema(
    {
        vol.Required("person_entity"): PERSON_ENTITY,
        vol.Required("sources"): vol.All(
            [SENSOR_ENTITY], vol.Length(min=1, max=MAX_SOURCES_PER_PERSON), _unique_sources
        ),
    }
)


def _unique_persons(persons: list[dict]) -> list[dict]:
    seen: set[str] = set()
    for person in persons:
        entity = person["person_entity"]
        if entity in seen:
            raise vol.Invalid("duplicate person in room")
        seen.add(entity)
    return persons


def _validate_window(data: dict) -> dict:
    if _minutes(data["window_start"]) >= _minutes(data["window_end"]):
        raise vol.Invalid("window start must be before window end")
    return data


WAKE_ROOM_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required("persons", default=list): vol.All(
                [PERSON_SCHEMA], vol.Length(min=0, max=MAX_PERSONS_PER_ROOM), _unique_persons
            ),
            vol.Required("window_start", default=DEFAULT_WINDOW_START): _time_of_day,
            vol.Required("window_end", default=DEFAULT_WINDOW_END): _time_of_day,
            vol.Required("min_comfort_minutes", default=DEFAULT_MIN_COMFORT_MINUTES): vol.All(
                _strict_int, vol.Range(min=MIN_COMFORT_MINUTES, max=MAX_COMFORT_MINUTES)
            ),
        }
    ),
    _validate_window,
)


def _validate_retained(value: Any) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict):
        raise vol.Invalid("retained must be a mapping")
    if len(value) > MAX_WAKE_ROOMS:
        raise vol.Invalid("too many retained persons")
    retained: dict[str, dict[str, str]] = {}
    for person_entity, days in value.items():
        PERSON_ENTITY(person_entity)
        if not isinstance(days, dict):
            raise vol.Invalid("retained days must be a mapping")
        if len(days) > MAX_RETAINED_DAYS:
            raise vol.Invalid("too many retained days")
        retained[person_entity] = {}
        for day, wake_time in days.items():
            _date_string(day)
            retained[person_entity][day] = _timestamp(wake_time)
    return retained


WAKE_SECTION_SCHEMA = vol.Schema(
    {
        vol.Required("rooms", default=dict): vol.All({_area_id: WAKE_ROOM_SCHEMA}, vol.Length(max=MAX_WAKE_ROOMS)),
        vol.Required("retained", default=dict): _validate_retained,
    }
)

#: Section ``wake`` ecrite par l'utilisateur : les reveils retenus sont internes.
WAKE_SET_SCHEMA = vol.Schema(
    {
        vol.Required("rooms", default=dict): vol.All({_area_id: WAKE_ROOM_SCHEMA}, vol.Length(max=MAX_WAKE_ROOMS)),
    }
)


def _validate_guest(data: dict) -> dict:
    rooms = data["guest_rooms"]
    schedules = data["guest_schedules"]
    if len(set(rooms)) != len(rooms):
        raise vol.Invalid("duplicate guest room")
    if not set(schedules).issubset(set(rooms)):
        raise vol.Invalid("guest schedule for a room that is not a guest room")
    return data


GUEST_SECTION_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required("guest_rooms", default=list): vol.All([_area_id], vol.Length(min=0, max=MAX_GUEST_ROOMS)),
            vol.Required("guest_schedules", default=dict): vol.All(
                {_area_id: SCHEDULE_ENTITY}, vol.Length(max=MAX_GUEST_ROOMS)
            ),
            vol.Optional("end_date", default=None): vol.Any(None, _date_string),
        }
    ),
    _validate_guest,
)


RUNTIME_SCHEMA = vol.Schema(
    {
        vol.Required("guest_mode_active", default=False): _strict_bool,
    }
)


def default_config() -> dict:
    """Configuration vide, avec les valeurs par defaut de la grille."""
    return {
        "wake": {"rooms": {}, "retained": {}},
        "guest": GUEST_SECTION_SCHEMA({}),
        "runtime": RUNTIME_SCHEMA({}),
    }


def validate_config(data: Any) -> dict:
    """Valide et normalise la configuration complete du store (strict)."""
    if not isinstance(data, dict):
        raise vol.Invalid("fork configuration must be a mapping")
    wake = WAKE_SECTION_SCHEMA(data.get("wake", {}))
    guest = GUEST_SECTION_SCHEMA(data.get("guest", {}))
    return {"wake": wake, "guest": guest}


def validate_section(section: str, config: Any) -> dict:
    """Valide une section ecrite par l'utilisateur (sans les reveils retenus)."""
    if section == SECTION_WAKE:
        return cast(dict, WAKE_SET_SCHEMA(config))
    if section == SECTION_GUEST:
        return cast(dict, GUEST_SECTION_SCHEMA(config))
    raise vol.Invalid("unknown section")


#: Migrations de version. Une entree par version source ; vide tant que le
#: schema reste en version 1.
_MIGRATIONS: dict[int, Callable[[dict], dict]] = {}


def migrate(data: Any, source_version: int | None = None) -> dict:
    """Applique les migrations successives depuis ``source_version``.

    La version du store HA fait foi ; aucune copie n'est stockee dans les
    donnees. Une donnee non-dict est refusee.
    """
    if not isinstance(data, dict):
        raise vol.Invalid("fork configuration must be a mapping")
    version = STORAGE_VERSION if source_version is None else source_version
    migrated = data
    while version < STORAGE_VERSION:
        migrator = _MIGRATIONS.get(version)
        if migrator is None:
            break
        migrated = migrator(migrated)
        version += 1
    return migrated


def _load_section(name: str, schema: Any, raw: Any) -> dict:
    """Valide une section ; une section illisible retombe sur ses defauts."""
    try:
        return cast(dict, schema({} if raw is None else raw))
    except Exception:  # noqa: BLE001 - any corrupt section falls back to defaults
        _LOGGER.warning("Stored fork %s section is invalid; using defaults for it", name)
        return cast(dict, schema({}))


def _clamp_stored_wake(raw: Any) -> Any:
    """Ramene dans les bornes une duree minimale stockee hors bornes (sans rien effacer)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("rooms"), dict):
        return raw
    rooms: dict = {}
    for area_id, room in raw["rooms"].items():
        value = room.get("min_comfort_minutes") if isinstance(room, dict) else None
        if isinstance(value, int) and not isinstance(value, bool):
            clamped = max(MIN_COMFORT_MINUTES, min(MAX_COMFORT_MINUTES, value))
            rooms[area_id] = {**room, "min_comfort_minutes": clamped}
        else:
            rooms[area_id] = room
    return {**raw, "rooms": rooms}


def _load_sections(data: Any) -> dict:
    """Valide chaque section independamment (repli par section)."""
    if not isinstance(data, dict):
        raise vol.Invalid("fork configuration must be a mapping")
    return {
        "wake": _load_section(SECTION_WAKE, WAKE_SECTION_SCHEMA, _clamp_stored_wake(data.get(SECTION_WAKE))),
        "guest": _load_section(SECTION_GUEST, GUEST_SECTION_SCHEMA, data.get(SECTION_GUEST)),
        "runtime": _load_section(SECTION_RUNTIME, RUNTIME_SCHEMA, data.get(SECTION_RUNTIME)),
    }


class _ForkStorage(Store[dict]):
    """Store HA avec migration de version branchee sur :func:`migrate`."""

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict,
    ) -> dict:
        try:
            old_major = int(old_major_version)
        except (TypeError, ValueError):
            _LOGGER.warning("Stored fork configuration has an invalid version; using defaults")
            return default_config()
        if old_major > STORAGE_VERSION:
            # A file written by a newer code cannot be read safely: keep the
            # fork quiet instead of failing RoomMind (S14).
            _LOGGER.warning("Stored fork configuration is newer than this version; using defaults")
            return default_config()
        try:
            return migrate(old_data, source_version=old_major)
        except Exception:  # noqa: BLE001 - a corrupt migration falls back to defaults
            _LOGGER.warning("Stored fork configuration could not be migrated; using defaults")
            return default_config()


class ForkStore:
    """Store HA du fork, separe du store amont."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict] = _ForkStorage(hass, STORAGE_VERSION, STORAGE_KEY)
        self._data: dict = default_config()

    async def async_load(self) -> None:
        """Charge la configuration, ou repart des defauts si elle est illisible.

        Une panne du fork ne doit jamais empecher RoomMind de demarrer (S14) :
        toute exception de lecture, de migration ou de validation est journalisee
        sans donnee personnelle (S9) et retombe sur une configuration vide.
        """
        try:
            stored = await self._store.async_load()
        except Exception:  # noqa: BLE001 - a broken fork file must not break RoomMind
            _LOGGER.warning("Stored fork configuration could not be read; using empty configuration")
            self._data = default_config()
            return
        if not stored:
            self._data = default_config()
            return
        try:
            self._data = _load_sections(migrate(stored, source_version=STORAGE_VERSION))
        except Exception:  # noqa: BLE001 - non-dict or wholly corrupt file
            _LOGGER.warning("Stored fork configuration is invalid; using empty configuration")
            self._data = default_config()

    async def _async_save(self) -> None:
        await self._store.async_save(self._data)

    def is_configured(self) -> bool:
        """Vrai des qu'une piece de reveil ou une chambre d'amis est configuree."""
        return bool(self._data["wake"]["rooms"] or self._data["guest"]["guest_rooms"])

    def get_config(self) -> dict:
        """Configuration exposee aux admins (sans les reveils retenus)."""
        return {
            "wake": {"rooms": copy.deepcopy(self._data["wake"]["rooms"])},
            "guest": copy.deepcopy(self._data["guest"]),
        }

    def get_wake_room(self, area_id: str) -> dict | None:
        room = self._data["wake"]["rooms"].get(area_id)
        return copy.deepcopy(room) if room is not None else None

    def get_guest(self) -> dict:
        return copy.deepcopy(self._data["guest"])

    def is_guest_mode_active(self) -> bool:
        """Vrai si le mode invite a ete active par l'utilisateur (A14)."""
        return cast(bool, self._data["runtime"]["guest_mode_active"])

    async def async_set_guest_mode_active(self, active: bool) -> None:
        """Active ou desactive le mode invite et persiste l'etat (A14).

        Cet etat est separe de la configuration ``guest`` : l'eteindre ne
        reecrit ni les chambres d'amis, ni leur planning, ni la date de fin.
        """
        if self._data["runtime"]["guest_mode_active"] == bool(active):
            return
        self._data["runtime"]["guest_mode_active"] = bool(active)
        await self._async_save()

    def get_retained_wakeup(self, person_entity: str, day: date | str) -> str | None:
        """Reveil retenu pour une personne un jour donne (A10), ISO ou ``None``."""
        key = day.isoformat() if isinstance(day, date) else day
        return cast("str | None", self._data["wake"]["retained"].get(person_entity, {}).get(key))

    async def async_remember_wakeup(self, person_entity: str, day: date, wake_time: datetime) -> None:
        """Memorise le reveil retenu du jour pour une personne (A10)."""
        PERSON_ENTITY(person_entity)
        if wake_time.tzinfo is None:
            raise vol.Invalid("timestamp must carry a timezone")
        retained = self._data["wake"]["retained"]
        if person_entity not in retained and len(retained) >= MAX_WAKE_ROOMS:
            raise vol.Invalid("too many retained persons")
        days = retained.setdefault(person_entity, {})
        days[day.isoformat()] = wake_time.isoformat()
        for old_day in sorted(days)[:-MAX_RETAINED_DAYS]:
            del days[old_day]
        await self._async_save()

    async def async_set_section(self, section: str, config: Any) -> dict:
        """Remplace une section apres validation stricte et persiste."""
        normalized = validate_section(section, config)
        if section == SECTION_WAKE:
            self._data["wake"]["rooms"] = normalized["rooms"]
            # S10: drop retained wake-ups of persons no room uses any more.
            persons = {person["person_entity"] for room in normalized["rooms"].values() for person in room["persons"]}
            retained = self._data["wake"]["retained"]
            for person_entity in list(retained):
                if person_entity not in persons:
                    del retained[person_entity]
        elif section == SECTION_GUEST:
            self._data["guest"] = normalized
        else:  # pragma: no cover - validate_section already raises
            raise vol.Invalid("unknown section")
        await self._async_save()
        return self.get_config()
