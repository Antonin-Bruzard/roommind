"""Mode invite (A14, criteres 8-11) : H2, interrupteur, date de fin, priorites."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from homeassistant.core import Context
from homeassistant.exceptions import Unauthorized

from custom_components.roommind import switch as switch_platform
from custom_components.roommind.const import DOMAIN
from custom_components.roommind.fork import (
    async_adjust_room as facade_adjust_room,
)
from custom_components.roommind.fork import (
    async_adjust_schedule_blocks,
    resolve_schedule_block_state,
)
from custom_components.roommind.fork.guest import (
    GUEST_MODE_ENTITY_ID,
    GUEST_MODE_UNIQUE_ID,
    GUEST_ROOM_MARKER,
    RoomMindGuestModeSwitch,
    async_adjust_room,
    async_setup_entities,
    async_start,
    is_guest_room,
)
from custom_components.roommind.fork.store import FORK_DATA_KEY, SECTION_GUEST, ForkStore
from tests.coordinator.conftest import SAMPLE_ROOM, _create_coordinator, _make_store_mock, make_mock_states_get

NOW = datetime(2026, 6, 21, 8, 0, tzinfo=UTC)
GUEST_AREA = "piece_invites"
OTHER_AREA = "piece_exemple"
GUEST_SCHEDULE = "schedule.guest"


@pytest_asyncio.fixture
async def guest_store(hass):
    """Fork store with one guest room and a mocked HA storage backend."""
    store = ForkStore(hass)
    store._store = AsyncMock()
    store._store.async_load = AsyncMock(return_value=None)
    store._store.async_save = AsyncMock()
    await store.async_load()
    await store.async_set_section(
        SECTION_GUEST,
        {
            "guest_rooms": [GUEST_AREA],
            "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE},
            "end_date": None,
        },
    )
    hass.data.setdefault(DOMAIN, {})[FORK_DATA_KEY] = store
    return store


def _room(area_id: str = GUEST_AREA) -> dict:
    return {
        "area_id": area_id,
        "schedules": [{"entity_id": "schedule.original"}],
        "schedule_selector_entity": "",
        "ignore_presence": False,
        "occupancy_eco_enabled": True,
        "override_heat": None,
        "override_cool": None,
        "override_until": None,
    }


# ---------------------------------------------------------------------------
# Critere 8 : planning invite, sans reveil, sans presence ni piece vide
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_critere_8_guest_room_follows_guest_schedule_and_ignores_presence(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    room = _room()
    settings = {"vacation_until": (NOW + timedelta(days=3)).timestamp(), "vacation_temp": 15.0}

    adjusted_room, adjusted_settings = await facade_adjust_room(hass, room, settings, now=NOW)

    assert adjusted_room["schedules"] == [{"entity_id": GUEST_SCHEDULE}]
    assert adjusted_room["schedule_selector_entity"] == ""
    assert adjusted_room["ignore_presence"] is True
    assert adjusted_room["occupancy_eco_enabled"] is False
    assert adjusted_room[GUEST_ROOM_MARKER] is True
    # Vacances neutralisees pour cette piece seulement (critere 9).
    assert adjusted_settings["vacation_until"] is None
    # Les objets amont ne sont pas touches.
    assert room["schedules"] == [{"entity_id": "schedule.original"}]
    assert room["ignore_presence"] is False


@pytest.mark.asyncio
async def test_critere_8_non_guest_room_is_untouched(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    room = _room(OTHER_AREA)
    settings = {"vacation_until": 12345.0, "vacation_temp": 15.0}

    adjusted_room, adjusted_settings = await async_adjust_room(hass, room, settings, now=NOW)

    assert adjusted_room == room
    assert adjusted_settings["vacation_until"] == 12345.0


@pytest.mark.asyncio
async def test_critere_8_wake_adjustment_is_skipped_for_guest_room(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    blocks = {"monday": [{"from": "06:30:00", "to": "08:30:00", "data": {"temperature": 20}}]}
    room = _room()
    room[GUEST_ROOM_MARKER] = True

    with patch("custom_components.roommind.fork.wake.async_adjust_schedule_blocks") as wake:
        adjusted = await async_adjust_schedule_blocks(hass, room, blocks)

    wake.assert_not_called()
    assert adjusted == blocks
    assert is_guest_room(room) is True


@pytest.mark.asyncio
async def test_critere_8_block_state_is_upstream_for_guest_room(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    room = _room()
    room[GUEST_ROOM_MARKER] = True

    with patch("custom_components.roommind.fork.wake.resolve_schedule_block_state") as wake:
        result = resolve_schedule_block_state(hass, room, {"monday": []}, False, True)

    wake.assert_not_called()
    assert result == (False, True)


# ---------------------------------------------------------------------------
# Critere 9 : invite prioritaire sur vacances dans les chambres d'amis
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_critere_9_vacation_stays_for_other_rooms(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    vacation_until = (NOW + timedelta(days=3)).timestamp()

    guest_room, guest_settings = await async_adjust_room(hass, _room(), {"vacation_until": vacation_until}, now=NOW)
    other_room, other_settings = await async_adjust_room(
        hass, _room(OTHER_AREA), {"vacation_until": vacation_until}, now=NOW
    )

    assert guest_settings["vacation_until"] is None
    assert guest_room["schedules"] == [{"entity_id": GUEST_SCHEDULE}]
    assert other_settings["vacation_until"] == vacation_until
    assert other_room["schedules"] == [{"entity_id": "schedule.original"}]


# ---------------------------------------------------------------------------
# Critere 10 : date de fin
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_critere_10_end_date_reached_turns_mode_off(hass, guest_store):
    await guest_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": [GUEST_AREA], "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE}, "end_date": "2026-06-20"},
    )
    await guest_store.async_set_guest_mode_active(True)

    adjusted_room, _ = await async_adjust_room(hass, _room(), {}, now=NOW)

    assert guest_store.is_guest_mode_active() is False
    assert adjusted_room["schedules"] == [{"entity_id": "schedule.original"}]
    # La configuration d'origine est intacte.
    guest = guest_store.get_guest()
    assert guest["end_date"] == "2026-06-20"
    assert guest["guest_rooms"] == [GUEST_AREA]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("now", "expected_active"),
    [
        (datetime(2026, 6, 20, 23, 59, tzinfo=UTC), True),  # veille
        (datetime(2026, 6, 21, 0, 0, tzinfo=UTC), True),  # jour de fin, matin
        (datetime(2026, 6, 21, 23, 59, tzinfo=UTC), True),  # jour de fin, 23:59
        (datetime(2026, 6, 22, 0, 0, tzinfo=UTC), False),  # lendemain 00:00
    ],
)
async def test_critere_10_end_date_is_inclusive(hass, guest_store, now, expected_active):
    await guest_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": [GUEST_AREA], "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE}, "end_date": "2026-06-21"},
    )
    await guest_store.async_set_guest_mode_active(True)

    adjusted_room, _ = await async_adjust_room(hass, _room(), {}, now=now)

    assert guest_store.is_guest_mode_active() is expected_active
    assert (GUEST_ROOM_MARKER in adjusted_room) is expected_active


@pytest.mark.asyncio
async def test_critere_10_past_end_date_turns_off_at_first_cycle(hass, guest_store):
    await guest_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": [GUEST_AREA], "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE}, "end_date": "2020-01-01"},
    )
    await guest_store.async_set_guest_mode_active(True)

    await async_adjust_room(hass, _room(), {}, now=NOW)

    assert guest_store.is_guest_mode_active() is False


@pytest.mark.asyncio
async def test_critere_10_switching_off_does_not_rewrite_the_guest_config(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    before = guest_store.get_guest()

    await guest_store.async_set_guest_mode_active(False)

    assert guest_store.is_guest_mode_active() is False
    assert guest_store.get_guest() == before


# ---------------------------------------------------------------------------
# Critere 11 : consigne manuelle prioritaire
# ---------------------------------------------------------------------------


def test_critere_11_manual_override_wins_over_guest_schedule(hass, mock_config_entry):
    coordinator = _create_coordinator(hass, mock_config_entry)
    room = _room()
    room[GUEST_ROOM_MARKER] = True
    room.update({"override_heat": 23.0, "override_cool": 25.0, "override_until": 9999999999.0})

    targets, reason = coordinator._resolve_target_temps_and_reason(
        room, {}, {"monday": []}, GUEST_SCHEDULE, room_vacant=False
    )

    assert targets.heat == 23.0
    assert targets.cool == 25.0
    assert reason == "override"


# ---------------------------------------------------------------------------
# Criteres 8 et 9 de bout en bout : un cycle complet du coordinateur
# ---------------------------------------------------------------------------


def _cycle_room(area_id: str, *, occupancy: bool = False) -> dict:
    room = dict(SAMPLE_ROOM)
    room.update(
        {
            "area_id": area_id,
            "devices": [],
            "thermostats": [],
            "acs": [],
            "schedules": [{"entity_id": f"schedule.{area_id}"}],
            "schedule_selector_entity": "",
            "occupancy_sensors": [f"binary_sensor.{area_id}_motion"] if occupancy else [],
            "occupancy_eco_enabled": occupancy,
        }
    )
    return room


def _cycle_settings(now: datetime) -> dict:
    return {
        "presence_enabled": True,
        "presence_persons": ["person.personne_a"],
        "presence_away_action": "off",
        "vacation_temp": 15.0,
        "vacation_until": (now + timedelta(days=3)).timestamp(),
    }


def _schedule_blocks() -> dict:
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    guest = {day: [{"from": "00:00:00", "to": "23:59:59", "data": {"heat_temperature": 21.0}}] for day in days}
    other = {day: [{"from": "00:00:00", "to": "23:59:59", "data": {"temperature": 19.0}}] for day in days}
    return {GUEST_SCHEDULE: guest, f"schedule.{OTHER_AREA}": other}


def _cycle_states_get(now: datetime):
    base = make_mock_states_get(person_states={"person.personne_a": "not_home"})
    schedule = SimpleNamespace(state="on", attributes={}, last_changed=now)
    occupancy = SimpleNamespace(state="off", last_changed=now - timedelta(hours=2))

    def _get(entity_id: str):
        if entity_id.startswith("schedule."):
            return schedule
        if entity_id.endswith("_motion"):
            return occupancy
        return base(entity_id)

    return _get


async def _run_guest_cycle(hass, mock_config_entry, guest_store, rooms, now):
    hass.data = {DOMAIN: {"store": _make_store_mock(rooms, settings=_cycle_settings(now))}}
    hass.data[DOMAIN][FORK_DATA_KEY] = guest_store
    hass.states.get = MagicMock(side_effect=_cycle_states_get(now))
    blocks = _schedule_blocks()

    async def _service_call(domain, service, data=None, **kwargs):
        if domain == "schedule" and service == "get_schedule":
            return {(data or {}).get("entity_id", ""): blocks.get((data or {}).get("entity_id", ""), {})}
        return None

    hass.services.async_call = AsyncMock(side_effect=_service_call)
    coordinator = _create_coordinator(hass, mock_config_entry)
    data = await coordinator._async_update_data()
    return data["rooms"]


@pytest.mark.asyncio
@pytest.mark.freeze_time("2026-06-21 08:00:00", tz_offset=0)
async def test_critere_8_coordinator_cycle_uses_the_guest_schedule(hass, mock_config_entry, guest_store):
    """Foyer absent, piece vide et vacances : la piece suit quand meme le planning invite."""
    await guest_store.async_set_guest_mode_active(True)
    now = datetime(2026, 6, 21, 8, 0, tzinfo=UTC)

    rooms = await _run_guest_cycle(
        hass,
        mock_config_entry,
        guest_store,
        {GUEST_AREA: _cycle_room(GUEST_AREA, occupancy=True)},
        now,
    )

    live = rooms[GUEST_AREA]
    assert live["heat_target"] == 21.0
    assert live["presence_away"] is False
    assert live["occupancy_vacant"] is False
    assert live["target_reason"] != "vacation"


@pytest.mark.asyncio
@pytest.mark.freeze_time("2026-06-21 08:00:00", tz_offset=0)
async def test_critere_9_coordinator_cycle_guest_wins_over_vacation(hass, mock_config_entry, guest_store):
    """Vacances actives : la chambre d'amis suit son planning, les autres restent en vacances."""
    await guest_store.async_set_guest_mode_active(True)
    now = datetime(2026, 6, 21, 8, 0, tzinfo=UTC)

    rooms = await _run_guest_cycle(
        hass,
        mock_config_entry,
        guest_store,
        {
            GUEST_AREA: _cycle_room(GUEST_AREA),
            OTHER_AREA: _cycle_room(OTHER_AREA),
        },
        now,
    )

    assert rooms[GUEST_AREA]["heat_target"] == 21.0
    assert rooms[GUEST_AREA]["target_reason"] != "vacation"
    assert rooms[OTHER_AREA]["heat_target"] == 15.0
    assert rooms[OTHER_AREA]["target_reason"] == "vacation"


# ---------------------------------------------------------------------------
# H5 : interrupteur, etat restaure, acces admin (ADR-019)
# ---------------------------------------------------------------------------


def _switch_coordinator(hass):
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.async_request_refresh = AsyncMock()
    hass.auth.async_get_user = AsyncMock()
    return coordinator


@pytest.mark.asyncio
async def test_switch_identity_and_restored_state(hass, guest_store):
    await guest_store.async_set_guest_mode_active(True)
    entity = RoomMindGuestModeSwitch(_switch_coordinator(hass), guest_store)

    assert entity.unique_id == GUEST_MODE_UNIQUE_ID
    assert entity.entity_id == GUEST_MODE_ENTITY_ID
    assert entity.is_on is True


@pytest.mark.asyncio
async def test_switch_attributes_expose_guest_rooms_and_end_date(hass, guest_store):
    """Chambres d'amis et date de fin sont lisibles par tous, sans planning ni personne."""
    await guest_store.async_set_section(
        SECTION_GUEST,
        {
            "guest_rooms": [GUEST_AREA],
            "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE},
            "end_date": "2026-12-31",
        },
    )
    entity = RoomMindGuestModeSwitch(_switch_coordinator(hass), guest_store)

    assert entity.extra_state_attributes == {"guest_rooms": [GUEST_AREA], "end_date": "2026-12-31"}
    exported = str(entity.extra_state_attributes)
    assert GUEST_SCHEDULE not in exported


@pytest.mark.asyncio
async def test_switch_attributes_follow_a_guest_config_change(hass, guest_store):
    entity = RoomMindGuestModeSwitch(_switch_coordinator(hass), guest_store)
    assert entity.extra_state_attributes == {"guest_rooms": [GUEST_AREA], "end_date": None}

    await guest_store.async_set_section(
        SECTION_GUEST,
        {
            "guest_rooms": [GUEST_AREA, OTHER_AREA],
            "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE, OTHER_AREA: "schedule.other_guest"},
            "end_date": "2026-12-31",
        },
    )

    assert entity.extra_state_attributes == {
        "guest_rooms": [GUEST_AREA, OTHER_AREA],
        "end_date": "2026-12-31",
    }


@pytest.mark.asyncio
async def test_switch_turn_on_and_off_persist(hass, guest_store):
    coordinator = _switch_coordinator(hass)
    coordinator.hass.auth.async_get_user.return_value = SimpleNamespace(is_admin=True)
    entity = RoomMindGuestModeSwitch(coordinator, guest_store)
    entity.async_set_context(Context(user_id="admin-1"))

    await entity.async_turn_on()
    assert guest_store.is_guest_mode_active() is True
    assert entity.is_on is True

    await entity.async_turn_off()
    assert guest_store.is_guest_mode_active() is False
    assert entity.is_on is False
    assert coordinator.async_request_refresh.await_count == 2


@pytest.mark.asyncio
async def test_switch_refuses_a_non_admin(hass, guest_store):
    coordinator = _switch_coordinator(hass)
    coordinator.hass.auth.async_get_user.return_value = SimpleNamespace(is_admin=False)
    entity = RoomMindGuestModeSwitch(coordinator, guest_store)
    entity.async_set_context(Context(user_id="user-1"))

    with pytest.raises(Unauthorized):
        await entity.async_turn_on()

    assert guest_store.is_guest_mode_active() is False
    coordinator.async_request_refresh.assert_not_awaited()


@pytest.mark.asyncio
async def test_switch_allows_a_call_without_user(hass, guest_store):
    coordinator = _switch_coordinator(hass)
    entity = RoomMindGuestModeSwitch(coordinator, guest_store)

    await entity.async_turn_on()

    assert guest_store.is_guest_mode_active() is True
    coordinator.hass.auth.async_get_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_setup_entities_adds_switch_only_for_guest_rooms(hass, mock_config_entry, guest_store):
    coordinator = _switch_coordinator(hass)
    hass.data[DOMAIN][mock_config_entry.entry_id] = coordinator
    add_entities = MagicMock()

    await async_setup_entities(hass, mock_config_entry, add_entities)

    add_entities.assert_called_once()
    entity = add_entities.call_args[0][0][0]
    assert isinstance(entity, RoomMindGuestModeSwitch)


@pytest.mark.asyncio
async def test_setup_entities_adds_nothing_without_guest_rooms(hass, mock_config_entry):
    store = ForkStore(hass)
    store._store = AsyncMock()
    store._store.async_load = AsyncMock(return_value=None)
    await store.async_load()
    hass.data[DOMAIN] = {FORK_DATA_KEY: store}
    add_entities = MagicMock()

    await async_setup_entities(hass, mock_config_entry, add_entities)

    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_setup_entities_adds_nothing_without_coordinator(hass, mock_config_entry, guest_store):
    add_entities = MagicMock()
    await async_setup_entities(hass, mock_config_entry, add_entities)
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_start_returns_an_unload(hass, mock_config_entry):
    unload = await async_start(hass, mock_config_entry)
    assert callable(unload)
    unload()


@pytest.mark.asyncio
async def test_switch_platform_hook_registers_the_guest_switch_for_real(hass, mock_config_entry, guest_store):
    """H5 est branche depuis l'amont : l'interrupteur arrive par la plateforme switch."""
    coordinator = _switch_coordinator(hass)
    coordinator.data = {"rooms": {}}
    upstream_store = MagicMock()
    upstream_store.get_rooms.return_value = {}
    coordinator._climate_control_switch_areas = set()
    coordinator._switch_entity_areas = set()
    hass.data[DOMAIN] = {
        mock_config_entry.entry_id: coordinator,
        "store": upstream_store,
        FORK_DATA_KEY: guest_store,
    }
    with patch("custom_components.roommind.switch.rooms_with_area", return_value={}):
        add_entities = MagicMock()
        await switch_platform.async_setup_entry(hass, mock_config_entry, add_entities)

    added = [entity for call in add_entities.call_args_list for entity in call.args[0]]
    assert any(isinstance(entity, RoomMindGuestModeSwitch) for entity in added)


# ---------------------------------------------------------------------------
# S14 : une panne du fork retombe sur l'amont
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_s14_missing_guest_schedule_falls_back_upstream(hass, guest_store):
    await guest_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": [GUEST_AREA], "guest_schedules": {}, "end_date": None},
    )
    await guest_store.async_set_guest_mode_active(True)
    room = _room()

    adjusted_room, _ = await async_adjust_room(hass, room, {"vacation_until": 1.0}, now=NOW)

    assert adjusted_room == room
    assert GUEST_ROOM_MARKER not in adjusted_room


@pytest.mark.asyncio
async def test_s14_mode_inactive_is_upstream(hass, guest_store):
    room = _room()
    adjusted_room, adjusted_settings = await async_adjust_room(hass, room, {"vacation_until": 1.0}, now=NOW)

    assert adjusted_room == room
    assert adjusted_settings["vacation_until"] == 1.0


@pytest.mark.asyncio
async def test_s14_store_failure_falls_back_upstream(hass, guest_store):
    guest_store.get_guest = MagicMock(side_effect=RuntimeError("boom"))
    room = _room()
    settings = {"vacation_until": 1.0}

    adjusted_room, adjusted_settings = await facade_adjust_room(hass, room, settings)

    assert adjusted_room == room
    assert adjusted_settings == settings


@pytest.mark.asyncio
async def test_h2_without_fork_store_is_upstream(hass):
    room = _room()
    adjusted_room, adjusted_settings = await async_adjust_room(hass, room, {"vacation_until": 1.0}, now=NOW)
    assert adjusted_room == room
    assert adjusted_settings == {"vacation_until": 1.0}


@pytest.mark.asyncio
@pytest.mark.freeze_time("2026-06-22 00:00:00", tz_offset=0)
async def test_critere_10_uses_home_assistant_time(hass, guest_store):
    """L'echeance est lue a l'heure HA (dt_util.now), sans horloge injectee."""
    await guest_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": [GUEST_AREA], "guest_schedules": {GUEST_AREA: GUEST_SCHEDULE}, "end_date": "2026-06-21"},
    )
    await guest_store.async_set_guest_mode_active(True)

    await async_adjust_room(hass, _room(), {})

    assert guest_store.is_guest_mode_active() is False
