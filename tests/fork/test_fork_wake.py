"""Tests du reveil du fork (A9, A10), criteres 1 a 7 de la spec du lot 2.

Les horodatages sont toujours fixes explicitement. Les noms de piece et de
personne sont neutres (S11).
"""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.util import dt as dt_util

from custom_components.roommind.const import DOMAIN
from custom_components.roommind.fork import async_adjust_schedule_blocks as facade_adjust_blocks
from custom_components.roommind.fork import wake as wake_adapter
from custom_components.roommind.fork.logic import wake as logic
from custom_components.roommind.fork.store import SECTION_WAKE, ForkStore
from custom_components.roommind.fork.wake import RoomMindWakeSensor
from custom_components.roommind.utils.schedule_utils import find_active_block


@pytest.fixture(autouse=True)
def _fixed_utc_timezone():
    """Heure figee : fuseau local HA = UTC, sauf test DST explicite (A16)."""
    original = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(UTC_TZ)
    yield
    dt_util.set_default_time_zone(original)


AREA = "piece_exemple"
PERSON_A = "person.personne_a"
PERSON_B = "person.personne_b"
SOURCE_A = "sensor.personne_a_next_alarm"
SOURCE_B = "sensor.personne_garmin"

PARIS = ZoneInfo("Europe/Paris")
UTC_TZ = ZoneInfo("UTC")


def _state(value: str, attributes: dict | None = None):
    state = MagicMock()
    state.state = value
    state.attributes = attributes or {}
    return state


def _set_states(hass, mapping: dict[str, tuple[str, dict | None] | None]):
    """Mock ``hass.states.get`` a partir d'un mapping entity_id -> (etat, attrs)."""

    def _get(entity_id):
        if entity_id not in mapping:
            return None
        value = mapping[entity_id]
        if value is None:
            return None
        return _state(value[0], value[1])

    hass.states.get = _get


def _person_source(person: str, sources: list[str]) -> dict:
    return {"person_entity": person, "sources": sources}


async def _configure(store, persons, *, window=("04:00:00", "11:00:00"), minimum=60):
    await store.async_set_section(
        SECTION_WAKE,
        {
            "rooms": {
                AREA: {
                    "persons": persons,
                    "window_start": window[0],
                    "window_end": window[1],
                    "min_comfort_minutes": minimum,
                }
            }
        },
    )
    return store


def _attach(hass, store):
    hass.data[DOMAIN] = {"fork": store}
    return store


def _day(now: datetime) -> str:
    return logic.WEEKDAYS[now.weekday()]


def _blocks(now: datetime, start="06:30:00", end="08:30:00", data=None):
    return {_day(now): [{"from": start, "to": end, "data": data or {"heat_temperature": 21.0}}]}


# ---------------------------------------------------------------------------
# Critere 1 : sources par personne
# ---------------------------------------------------------------------------


def test_criterion1_source_state_and_garmin_attribute_are_combined():
    state = "2026-06-01T07:10:00+02:00"
    attributes = {"next_alarms": ["2026-06-01T05:50:00+02:00", "2026-06-01T06:30:00+02:00"]}

    candidates = logic.source_wake_candidates(state, attributes)

    assert [wake.isoformat() for wake in candidates] == [
        "2026-06-01T07:10:00+02:00",
        "2026-06-01T05:50:00+02:00",
        "2026-06-01T06:30:00+02:00",
    ]


@pytest.mark.parametrize(
    ("state", "attributes"),
    [
        ("unavailable", None),
        ("unknown", {"next_alarms": "not-a-list"}),
        ("", {}),
        ("not-a-date", {}),
        ("2026-06-01T05:50:00", {}),
        (None, {}),
        (42, {}),
        ("bad-date", {"next_alarms": ["bad", None, {"other": 1}]}),
    ],
)
def test_criterion1_invalid_and_unavailable_sources_are_ignored(state, attributes):
    assert logic.source_wake_candidates(state, attributes) == []


def test_criterion1_garmin_items_accept_dict_timestamps_and_are_bounded():
    items = [{"timestamp": f"2026-06-01T{h:02d}:00:00+02:00"} for h in range(6)]
    items += [{"datetime": "2026-06-01T09:00:00+02:00"}, {"bad": 1}, 12]
    candidates = logic.source_wake_candidates("unavailable", {"next_alarms": items})
    assert len(candidates) == 7
    assert logic.source_wake_candidates(
        "unavailable", {"next_alarms": ["2026-06-01T05:50:00+02:00" for _ in range(100)]}
    ) == logic.source_wake_candidates(
        "unavailable", {"next_alarms": ["2026-06-01T05:50:00+02:00" for _ in range(logic.MAX_NEXT_ALARMS)]}
    )


def test_criterion1_earliest_valid_source_wins():
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    candidates = logic.source_wake_candidates(
        "2026-06-01T07:10:00+00:00",
        {"next_alarms": ["2026-06-01T05:50:00+00:00", "2026-06-01T06:30:00+00:00"]},
    )
    assert logic.select_person_wake(
        candidates, retained=None, now=now, window_start_minutes=240, window_end_minutes=660
    ) == datetime(2026, 6, 1, 5, 50, tzinfo=UTC)


def test_criterion1_datetime_object_and_naive_inputs():
    aware = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)
    assert logic.parse_wake_timestamp(aware) is aware
    assert logic.parse_wake_timestamp(datetime(2026, 6, 1, 5, 50)) is None
    assert logic.parse_wake_timestamp(None) is None


def test_criterion1_garmin_list_uses_every_entry_even_when_the_first_is_evening():
    """m3 : format reel Garmin (liste ISO avec decalage), premiere entree du soir."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    state = "2026-06-01T19:00:00+00:00"
    attributes = {
        "next_alarms": [
            "2026-06-01T19:00:00+00:00",
            "2026-06-01T07:10:00+00:00",
            "2026-06-02T09:00:00+00:00",
        ]
    }
    candidates = logic.source_wake_candidates(state, attributes)

    selected = logic.select_person_wake(
        candidates, retained=None, now=now, window_start_minutes=240, window_end_minutes=660
    )

    assert selected == datetime(2026, 6, 1, 7, 10, tzinfo=UTC)


@pytest.mark.asyncio
async def test_criterion1_garmin_evening_and_tomorrow_entries_leave_today_unchanged(hass, fork_store):
    """m3 : ni l'alarme du soir ni celle de demain ne deviennent le reveil du jour."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_B])]))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_B: (
                "2026-06-01T19:00:00+00:00",
                {"next_alarms": ["2026-06-01T19:00:00+00:00", "2026-06-02T09:00:00+00:00"]},
            ),
        },
    )
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks


# ---------------------------------------------------------------------------
# Critere 2 : reveil de la piece (presence, fenetre, deja passe)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_criterion2_earliest_present_person_wins_absent_is_ignored(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)  # lundi
    _attach(
        hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A]), _person_source(PERSON_B, [SOURCE_B])])
    )
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            PERSON_B: ("not_home", None),
            SOURCE_A: ("2026-06-01T07:10:00+00:00", None),
            SOURCE_B: ("2026-06-01T05:00:00+00:00", None),
        },
    )
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result[_day(now)][0]["from"] == "07:10:00"
    assert fork_store.get_retained_wakeup(PERSON_B, now.date()) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("now", "wake", "window"),
    [
        (datetime(2026, 6, 1, 3, 0, tzinfo=UTC), "2026-06-01T12:00:00+00:00", ("04:00:00", "11:00:00")),
        (datetime(2026, 6, 1, 3, 0, tzinfo=UTC), "2026-06-01T02:00:00+00:00", ("04:00:00", "11:00:00")),
        (datetime(2026, 6, 1, 6, 0, tzinfo=UTC), "2026-06-01T05:50:00+00:00", ("04:00:00", "11:00:00")),
        (datetime(2026, 6, 1, 3, 0, tzinfo=UTC), "2026-06-02T05:50:00+00:00", ("04:00:00", "11:00:00")),
        (datetime(2026, 6, 1, 3, 0, tzinfo=UTC), "2026-06-01T05:50:00+00:00", ("05:00:00", "05:30:00")),
    ],
)
async def test_criterion2_out_of_window_passed_or_other_day_keeps_planning(hass, fork_store, now, wake, window):
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])], window=window))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: (wake, None)})
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) is None


@pytest.mark.asyncio
async def test_criterion2_unknown_presence_counts_as_present(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("unknown", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "05:50:00"


@pytest.mark.asyncio
async def test_criterion2_missing_person_entity_counts_as_present(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "05:50:00"


def test_criterion2_select_room_wake_ignores_none():
    wake = datetime(2026, 6, 1, 7, 10, tzinfo=UTC)
    assert logic.select_room_wake([None, wake, None]) == wake
    assert logic.select_room_wake([None]) is None


# ---------------------------------------------------------------------------
# Critere 3 : ajustement du premier creneau confort du matin
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_criterion3_first_morning_block_starts_at_wake(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)
    block = result[_day(now)][0]

    assert (block["from"], block["to"]) == ("05:50:00", "08:30:00")
    assert blocks[_day(now)][0]["from"] == "06:30:00"  # entree non mutee


@pytest.mark.asyncio
async def test_criterion3_late_wake_runs_at_least_min_comfort(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])], minimum=60))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T09:00:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "09:00:00"
    assert result[_day(now)][0]["to"] == "10:00:00"


def test_criterion3_adjust_keeps_other_keys_and_missing_end():
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    blocks = {_day(now): [{"from": "06:30:00", "data": {"preheat": 30}}]}
    wake = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)

    result = logic.apply_wake_to_schedule(
        blocks, wake, now=now, window_start_minutes=240, window_end_minutes=660, min_comfort_minutes=60
    )

    assert result[_day(now)][0] == {"from": "05:50:00", "to": "06:50:00", "data": {"preheat": 30}}
    assert blocks[_day(now)][0]["from"] == "06:30:00"


def test_criterion3_no_eligible_block_or_schedule_returns_input():
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    wake = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)
    kwargs = dict(now=now, window_start_minutes=240, window_end_minutes=660, min_comfort_minutes=60)

    before_window = {_day(now): [{"from": "03:00:00", "to": "08:00:00", "data": {}}]}
    assert logic.apply_wake_to_schedule(before_window, wake, **kwargs) is before_window
    assert logic.apply_wake_to_schedule(None, wake, **kwargs) is None
    assert logic.apply_wake_to_schedule({}, wake, **kwargs) == {}


def test_criterion3_block_parsing_helpers():
    assert logic.minutes_of_day(time(6, 30)) == 390
    assert logic.minutes_of_day("06:30:15") == 390
    assert logic.minutes_of_day("bad") is None
    assert logic.minutes_of_day("25:00") is None
    assert logic.minutes_of_day(42) is None  # type: ignore[arg-type]
    assert logic.find_morning_block("not-a-list", window_start_minutes=0, window_end_minutes=1440) is None
    assert logic.find_morning_block([None, {"from": "bad"}], window_start_minutes=0, window_end_minutes=1440) is None


def test_criterion3_end_is_capped_at_end_of_day():
    day_blocks = [{"from": "06:00:00", "to": "07:00:00"}]
    wake = datetime(2026, 6, 1, 22, 30, tzinfo=UTC)
    adjusted = logic.adjust_morning_block(day_blocks, 0, wake, min_comfort_minutes=24 * 60)
    assert adjusted[0]["to"] == "23:59:59"


def test_criterion3_window_falls_back_to_defaults():
    assert logic.wake_window_minutes({}) == (240, 660)
    assert logic.wake_window_minutes({"window_start": "bad", "window_end": "11:00"}) == (240, 660)
    assert logic.wake_window_minutes({"window_start": "11:00", "window_end": "04:00"}) == (240, 660)


@pytest.mark.asyncio
async def test_criterion3_an_overlapping_previous_block_is_truncated(hass, fork_store):
    """m2 : le confort demarre au reveil, meme si le bloc precedent le chevauche."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})
    blocks = {
        _day(now): [
            {"from": "00:00:00", "to": "06:00:00", "data": {"temperature": 17.0}},
            {"from": "06:30:00", "to": "08:30:00", "data": {"temperature": 21.0}},
        ]
    }

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)
    day_blocks = result[_day(now)]

    assert day_blocks[0]["to"] == "05:50:00"
    assert day_blocks[1]["from"] == "05:50:00"
    at_wake = datetime(2026, 6, 1, 5, 55, tzinfo=UTC).timestamp()
    assert find_active_block(result, at_wake) == {"temperature": 21.0}


# ---------------------------------------------------------------------------
# Critere 4 : reveil retenu (A10)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_criterion4_retained_survives_source_advancing_to_next_alarm(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    states = {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)}
    _set_states(hass, states)
    first = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-06-01T05:50:00+00:00"

    # L'alarme sonne : la source passe a l'alarme du lendemain.
    states[SOURCE_A] = ("2026-06-02T05:50:00+00:00", None)
    _set_states(hass, states)
    second = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert second[_day(now)][0]["from"] == first[_day(now)][0]["from"] == "05:50:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-06-01T05:50:00+00:00"


@pytest.mark.asyncio
async def test_criterion4_retained_is_reused_after_restart(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    await fork_store.async_remember_wakeup(PERSON_A, now.date(), datetime(2026, 6, 1, 5, 50, tzinfo=UTC))
    # Apres redemarrage la source ne montre que l'alarme du lendemain.
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-02T05:50:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "05:50:00"


@pytest.mark.asyncio
async def test_criterion4_earlier_source_replaces_a_future_retained_wake(hass, fork_store):
    """B1 : avant la sonnerie, une source plus tot reapparue remplace le retenu."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    await fork_store.async_remember_wakeup(PERSON_A, now.date(), datetime(2026, 6, 1, 7, 10, tzinfo=UTC))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "05:50:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-06-01T05:50:00+00:00"


@pytest.mark.asyncio
async def test_criterion4_later_wake_before_the_bell_replaces_the_future_retained(hass, fork_store):
    """B1 : un reveil reprogramme avant la sonnerie est pris en compte."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    await fork_store.async_remember_wakeup(PERSON_A, now.date(), datetime(2026, 6, 1, 5, 50, tzinfo=UTC))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T09:00:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "09:00:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-06-01T09:00:00+00:00"


@pytest.mark.asyncio
async def test_criterion4_a_source_updated_later_in_the_night_wins(hass, fork_store):
    """B1 : une seconde source qui se met a jour avant la sonnerie gagne."""
    now = datetime(2026, 6, 1, 1, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A, SOURCE_B])]))
    states = {
        PERSON_A: ("home", None),
        SOURCE_A: ("unavailable", None),
        SOURCE_B: ("unavailable", None),
    }
    _set_states(hass, states)
    first = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)
    assert first is not None
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) is None

    states[SOURCE_A] = ("2026-06-01T07:10:00+00:00", None)
    _set_states(hass, states)
    await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-06-01T07:10:00+00:00"

    states[SOURCE_B] = ("2026-06-01T05:50:00+00:00", None)
    _set_states(hass, states)
    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "05:50:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-06-01T05:50:00+00:00"


@pytest.mark.asyncio
async def test_criterion4_store_is_written_only_when_the_retained_wake_changes(hass, fork_store):
    """B1 : un cycle identique ne reecrit pas le store."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})
    blocks = _blocks(now)

    await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)
    fork_store._store.async_save.reset_mock()
    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    fork_store._store.async_save.assert_not_called()
    assert result[_day(now)][0]["from"] == "05:50:00"


@pytest.mark.asyncio
async def test_criterion4_passed_retained_wake_is_not_replaced_by_a_later_source(hass, fork_store):
    """B1 : une fois l'heure passee, le retenu garde la main (A10)."""
    now = datetime(2026, 6, 1, 6, 30, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    retained = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)
    await fork_store.async_remember_wakeup(PERSON_A, now.date(), retained)
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T09:00:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "05:50:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == retained.isoformat()


@pytest.mark.asyncio
async def test_criterion4_absent_person_retained_wake_removes_the_morning_slot(hass, fork_store):
    """m1 : un retenu d'absent ne lance pas de confort, il retire le creneau ; l'entite garde la valeur."""
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    retained = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)
    await fork_store.async_remember_wakeup(PERSON_A, now.date(), retained)
    _set_states(hass, {PERSON_A: ("not_home", None), SOURCE_A: ("2026-06-02T05:50:00+00:00", None)})
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    # ADR-021 : un retenu d'une personne absente ne lance pas un confort, il
    # retire le creneau du matin ; l'entite garde la valeur retenue.
    assert result[_day(now)] == []
    entity = RoomMindWakeSensor(hass, None, PERSON_A)
    with patch("custom_components.roommind.fork.wake.dt_util.now", return_value=now):
        assert entity.native_value == retained


# ---------------------------------------------------------------------------
# Critere 5 : entite sensor.roommind_wake_<personne>
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_criterion5_entity_is_created_with_expected_identity(hass, fork_store):
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    add_entities = MagicMock()

    await wake_adapter.async_setup_entities(hass, MagicMock(entry_id="test_entry_id"), add_entities)

    entities = add_entities.call_args[0][0]
    assert len(entities) == 1
    entity = entities[0]
    assert entity.entity_id == "sensor.roommind_wake_personne_a"
    assert entity.unique_id == "roommindfork_wake_personne_a"
    assert entity.device_class == SensorDeviceClass.TIMESTAMP


@pytest.mark.asyncio
async def test_criterion5_entity_deduplicates_person_across_rooms(hass, fork_store):
    await fork_store.async_set_section(
        SECTION_WAKE,
        {
            "rooms": {
                AREA: {"persons": [_person_source(PERSON_A, [SOURCE_A])]},
                "piece_invites": {"persons": [_person_source(PERSON_A, [SOURCE_A])]},
            }
        },
    )
    _attach(hass, fork_store)
    add_entities = MagicMock()

    await wake_adapter.async_setup_entities(hass, MagicMock(entry_id="test_entry_id"), add_entities)

    assert len(add_entities.call_args[0][0]) == 1


@pytest.mark.asyncio
async def test_criterion5_entity_value_is_retained_wake_or_unknown(hass, fork_store):
    _attach(hass, fork_store)
    fix = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)
    entity = RoomMindWakeSensor(hass, None, PERSON_A)

    assert entity.native_value is None

    await fork_store.async_remember_wakeup(PERSON_A, date(2026, 6, 1), fix)
    with patch("custom_components.roommind.fork.wake.dt_util.now", return_value=datetime(2026, 6, 1, 4, 0, tzinfo=UTC)):
        assert entity.native_value == fix


@pytest.mark.asyncio
async def test_criterion5_entity_unknown_without_store(hass):
    hass.data[DOMAIN] = {}
    assert RoomMindWakeSensor(hass, None, PERSON_A).native_value is None


@pytest.mark.asyncio
async def test_criterion5_setup_without_store_does_nothing(hass):
    hass.data[DOMAIN] = {}
    add_entities = MagicMock()
    await wake_adapter.async_setup_entities(hass, MagicMock(entry_id="test_entry_id"), add_entities)
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_criterion5_only_created_when_configured(hass, fork_store):
    _attach(hass, fork_store)
    add_entities = MagicMock()

    await wake_adapter.async_setup_entities(hass, MagicMock(entry_id="test_entry_id"), add_entities)

    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_criterion5_entity_subscribes_to_coordinator(hass, fork_store):
    coordinator = MagicMock()
    coordinator.async_add_listener.return_value = MagicMock()
    entity = RoomMindWakeSensor(hass, coordinator, PERSON_A)
    entity.async_on_remove = MagicMock()

    await entity.async_added_to_hass()

    coordinator.async_add_listener.assert_called_once()
    entity.async_on_remove.assert_called_once()


@pytest.mark.asyncio
async def test_criterion5_entity_without_coordinator_does_not_subscribe(hass, fork_store):
    entity = RoomMindWakeSensor(hass, None, PERSON_A)
    await entity.async_added_to_hass()  # no-op, ne leve pas


# ---------------------------------------------------------------------------
# Critere 6 : changements d'heure (Europe/Paris)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_criterion6_spring_forward(hass, fork_store):
    """29 mars 2026 : 02:00 -> 03:00. Reveil a 04:10 heure locale (CEST)."""
    dt_util.set_default_time_zone(PARIS)
    now = datetime(2026, 3, 29, 3, 30, tzinfo=PARIS)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-03-29T04:10:00+02:00", None)})
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result[_day(now)][0]["from"] == "04:10:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-03-29T04:10:00+02:00"


@pytest.mark.asyncio
async def test_criterion6_fall_back(hass, fork_store):
    """25 octobre 2026 : 03:00 -> 02:00. Reveil a 06:40 heure locale (CET)."""
    dt_util.set_default_time_zone(PARIS)
    now = datetime(2026, 10, 25, 1, 30, tzinfo=PARIS)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-10-25T06:40:00+01:00", None)})
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result[_day(now)][0]["from"] == "06:40:00"
    assert fork_store.get_retained_wakeup(PERSON_A, now.date()) == "2026-10-25T06:40:00+01:00"


@pytest.mark.asyncio
async def test_criterion6_offset_from_another_zone_is_converted_to_local(hass, fork_store):
    """Un capteur en UTC reste compare dans le fuseau local, y compris au changement d'heure."""
    dt_util.set_default_time_zone(PARIS)
    now = datetime(2026, 3, 29, 1, 30, tzinfo=PARIS)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    # 05:10 UTC = 07:10 CEST le meme jour.
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-03-29T05:10:00+00:00", None)})

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert result[_day(now)][0]["from"] == "07:10:00"


# ---------------------------------------------------------------------------
# Critere 7 : S14 (repli neutre) et S20 (rien dans les exports)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_criterion7_s14_fork_error_keeps_upstream_schedule_and_neutral_log(hass, fork_store, caplog):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})
    blocks = _blocks(now)

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    with patch("custom_components.roommind.fork.wake.async_adjust_schedule_blocks", new=_boom):
        result = await facade_adjust_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks
    assert "person.personne_a" not in caplog.text
    assert "05:50" not in caplog.text
    assert "Fork schedule adjustment failed" in caplog.text


@pytest.mark.asyncio
async def test_criterion7_s14_bad_source_does_not_raise(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A, SOURCE_B])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("garbage", None), SOURCE_B: None})
    blocks = _blocks(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks


@pytest.mark.asyncio
async def test_criterion7_s20_wake_data_absent_from_diagnostics(hass, mock_config_entry, fork_store):
    from custom_components.roommind.diagnostics import async_get_config_entry_diagnostics
    from tests.test_diagnostics import _make_coordinator

    await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])])
    await fork_store.async_remember_wakeup(PERSON_A, date(2026, 6, 1), datetime(2026, 6, 1, 5, 50, tzinfo=UTC))
    room_store = MagicMock()
    room_store.get_settings.return_value = {}
    room_store.get_rooms.return_value = {AREA: {"thermostats": ["climate.trv"]}}
    hass.data[DOMAIN] = {
        "store": room_store,
        "coordinator": _make_coordinator(rooms={}),
        "fork": fork_store,
    }

    export = str(await async_get_config_entry_diagnostics(hass, mock_config_entry))

    assert PERSON_A not in export
    assert SOURCE_A not in export
    assert "05:50" not in export


# ---------------------------------------------------------------------------
# H4 : on/off deduit des blocs ajustes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_h4_adjusted_block_turns_room_on_even_if_schedule_entity_is_off(hass, fork_store):
    now = datetime(2026, 6, 1, 5, 55, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    # Le reveil a sonne plus tot : il est deja retenu pour le jour (A10).
    await fork_store.async_remember_wakeup(PERSON_A, now.date(), datetime(2026, 6, 1, 5, 50, tzinfo=UTC))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-02T05:50:00+00:00", None)})
    original = _blocks(now)
    adjusted = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, original, now=now)

    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, adjusted, False, False, now=now) == (
        False,
        True,
    )


@pytest.mark.asyncio
async def test_h4_late_wake_keeps_room_off_until_the_adjusted_block(hass, fork_store):
    now = datetime(2026, 6, 1, 7, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T09:00:00+00:00", None)})
    adjusted = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _blocks(now), now=now)

    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, adjusted, False, True, now=now) == (
        False,
        False,
    )


@pytest.mark.asyncio
async def test_h4_without_wake_or_configuration_keeps_upstream_state(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, _blocks(now), True, False) == (
        True,
        False,
    )
    _attach(hass, fork_store)
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, _blocks(now), True, False) == (
        True,
        False,
    )
    await _configure(fork_store, [])
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, _blocks(now), True, False) == (
        True,
        False,
    )
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, None, True, False) == (True, False)


@pytest.mark.asyncio
async def test_h4_does_not_override_when_wake_was_not_applied(hass, fork_store):
    now = datetime(2026, 6, 1, 5, 55, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T05:50:00+00:00", None)})
    unadjusted = _blocks(now)  # le reveil n'a pas ete applique a ces blocs

    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, unadjusted, True, False, now=now) == (
        True,
        False,
    )


@pytest.mark.asyncio
async def test_h4_wake_outside_the_received_blocks_is_not_applied(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("2026-06-01T07:10:00+00:00", None)})

    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, _blocks(now), True, False, now=now) == (
        True,
        False,
    )


@pytest.mark.asyncio
async def test_h4_absent_person_leaves_the_state_unchanged(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    _set_states(hass, {PERSON_A: ("not_home", None), SOURCE_A: ("2026-06-01T07:10:00+00:00", None)})

    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, _blocks(now), True, False, now=now) == (
        True,
        False,
    )


def test_h4_wake_matches_blocks_helpers():
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    wake = datetime(2026, 6, 1, 5, 50, tzinfo=UTC)
    kwargs = dict(now=now, window_start_minutes=240, window_end_minutes=660)
    assert logic.wake_matches_blocks("bad", wake, **kwargs) is False
    assert logic.wake_matches_blocks({}, wake, **kwargs) is False
    assert logic.wake_matches_blocks({_day(now): [None]}, wake, **kwargs) is False


# ---------------------------------------------------------------------------
# Demarrage et cas limites de l'adaptateur
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_start_returns_noop_unload(hass, mock_config_entry):
    unload = await wake_adapter.async_start(hass, mock_config_entry)
    assert callable(unload)
    assert unload() is None


@pytest.mark.asyncio
async def test_adjust_without_store_or_room_config_returns_input(hass, fork_store):
    now = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    blocks = _blocks(now)
    assert await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now) is blocks
    _attach(hass, fork_store)
    assert await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now) is blocks
    await _configure(fork_store, [])
    assert await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now) is blocks
    assert (
        await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": "piece_invites"}, blocks, now=now) is blocks
    )


def test_local_now_handles_naive_and_aware():
    aware = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)
    assert wake_adapter._local_now(aware) == aware
    naive = datetime(2026, 6, 1, 3, 0)
    assert wake_adapter._local_now(naive).tzinfo is not None
    patched = datetime(2026, 6, 1, 4, 0, tzinfo=UTC)
    with patch("custom_components.roommind.fork.wake.dt_util.now", return_value=patched):
        assert wake_adapter._local_now(None) == patched


# ---------------------------------------------------------------------------
# ADR-021 : retour en eco au depart de la personne reveillee (criteres 1 a 12)
# ---------------------------------------------------------------------------


def _morning_and_midday(now: datetime) -> dict:
    return {
        _day(now): [
            {"from": "06:00:00", "to": "10:00:00", "data": {"heat_temperature": 21.0, "cool_temperature": 24.0}},
            {"from": "10:00:00", "to": "12:00:00", "data": {"heat_temperature": 20.0, "cool_temperature": 25.0}},
        ]
    }


def _two_persons() -> list[dict]:
    return [_person_source(PERSON_A, [SOURCE_A]), _person_source(PERSON_B, [SOURCE_B])]


@pytest.mark.asyncio
async def test_departure1_wake_of_present_person_starts_the_slot(hass, fork_store):
    """Critere 1 : A presente sans reveil, B presente reveillee 06:24 -> confort depuis 06:24."""
    now = datetime(2026, 6, 1, 7, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("home", None),
            SOURCE_B: ("2026-06-02T06:24:00+00:00", None),
        },
    )
    blocks = _morning_and_midday(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result[_day(now)][0]["from"] == "06:24:00"
    assert result[_day(now)][0]["to"] == "10:00:00"


@pytest.mark.asyncio
async def test_departure2_departure_removes_morning_slot_and_next_block_applies(hass, fork_store):
    """Critere 2 : B absente a 08:00 -> hors creneau ; a 10:30 le bloc 10:00-12:00 s'applique."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("not_home", None),
            SOURCE_B: ("2026-06-02T06:24:00+00:00", None),
        },
    )
    blocks = _morning_and_midday(now)

    adjusted = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    day_blocks = adjusted[_day(now)]
    assert [block["from"] for block in day_blocks] == ["10:00:00"]
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, adjusted, False, True, now=now) == (
        False,
        False,
    )

    later = datetime(2026, 6, 1, 10, 30, tzinfo=UTC)
    adjusted_later = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=later)
    assert [block["from"] for block in adjusted_later[_day(now)]] == ["10:00:00"]
    assert wake_adapter.resolve_schedule_block_state(
        hass, {"area_id": AREA}, adjusted_later, False, True, now=later
    ) == (False, True)


@pytest.mark.asyncio
async def test_departure3_returning_person_restores_comfort(hass, fork_store):
    """Critere 3 : B revient a 08:30 -> confort jusqu'a 10:00."""
    now = datetime(2026, 6, 1, 8, 30, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("home", None),
            SOURCE_B: ("2026-06-02T06:24:00+00:00", None),
        },
    )
    blocks = _morning_and_midday(now)

    adjusted = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert adjusted[_day(now)][0]["from"] == "06:24:00"
    assert adjusted[_day(now)][0]["to"] == "10:00:00"
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, adjusted, False, True, now=now) == (
        False,
        True,
    )


@pytest.mark.asyncio
async def test_departure4_present_wake_still_wins_over_departure(hass, fork_store):
    """Critere 4 : A reveillee 09:00, B partie 08:00 -> eco 08:00-09:00, confort 09:00-10:00."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    _attach(
        hass,
        await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A]), _person_source(PERSON_B, [SOURCE_B])]),
    )
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 0, tzinfo=UTC))
    _set_states(
        hass,
        {PERSON_A: ("home", None), PERSON_B: ("not_home", None), SOURCE_A: ("2026-06-01T09:00:00+00:00", None)},
    )
    blocks = _morning_and_midday(now)

    adjusted = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert adjusted[_day(now)][0]["from"] == "09:00:00"
    assert wake_adapter.resolve_schedule_block_state(hass, {"area_id": AREA}, adjusted, False, True, now=now) == (
        False,
        False,
    )
    nine_thirty = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
    assert wake_adapter.resolve_schedule_block_state(
        hass, {"area_id": AREA}, adjusted, False, True, now=nine_thirty
    ) == (False, True)


@pytest.mark.asyncio
async def test_departure5_absent_since_yesterday_keeps_planning(hass, fork_store):
    """Critere 5 : B absente depuis la veille (sans reveil retenu), A sans reveil -> planning inchange."""
    now = datetime(2026, 6, 1, 7, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("not_home", None),
            SOURCE_B: ("unavailable", None),
        },
    )
    blocks = _morning_and_midday(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("day_offset", "hour", "minute"),
    [
        (-1, 6, 24),  # retenu date d'hier
        (0, 12, 0),  # retenu hors fenetre (apres 11:00)
        (0, 3, 30),  # retenu avant la fenetre (avant 04:00)
    ],
)
async def test_departure6_retained_yesterday_or_out_of_window_keeps_planning(
    hass, fork_store, day_offset, hour, minute
):
    """Critere 6 : retenu d'hier ou hors fenetre (avant/apres) -> planning inchange."""
    now = datetime(2026, 6, 1, 7, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    retained_day = now.date() + timedelta(days=day_offset)
    await fork_store.async_remember_wakeup(
        PERSON_B, retained_day, datetime.combine(retained_day, time(hour, minute), tzinfo=UTC)
    )
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("not_home", None),
            SOURCE_B: ("unavailable", None),
        },
    )
    blocks = _morning_and_midday(now)

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks


@pytest.mark.asyncio
async def test_departure7_retained_reloaded_from_storage_still_removes_slot(hass, fork_store):
    """Critere 7 : un nouveau store recharge depuis le stockage garde le retenu et retire le creneau."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    stored = copy.deepcopy(fork_store._store.async_save.call_args.args[0])

    reloaded = ForkStore(hass)
    reloaded._store = AsyncMock()
    reloaded._store.async_load = AsyncMock(return_value=stored)
    reloaded._store.async_save = AsyncMock()
    await reloaded.async_load()
    assert reloaded.get_retained_wakeup(PERSON_B, now.date()) == "2026-06-01T06:24:00+00:00"
    _attach(hass, reloaded)

    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("not_home", None),
            SOURCE_B: ("2026-06-02T06:24:00+00:00", None),
        },
    )

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _morning_and_midday(now), now=now)

    assert [block["from"] for block in result[_day(now)]] == ["10:00:00"]


@pytest.mark.asyncio
@pytest.mark.parametrize("presence", ["unknown", "unavailable"])
async def test_departure8_unknown_presence_counts_as_present(hass, fork_store, presence):
    """Critere 8 : position unknown/unavailable -> B presente, confort maintenu."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: (presence, None),
            SOURCE_B: ("2026-06-02T06:24:00+00:00", None),
        },
    )

    result = await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, _morning_and_midday(now), now=now)

    assert result[_day(now)][0]["from"] == "06:24:00"


@pytest.mark.asyncio
async def test_departure9_unconfigured_absent_person_or_room_has_no_effect(hass, fork_store):
    """Critere 9 (A8) : personne absente non configuree ou piece sans reveil -> aucun effet."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, [_person_source(PERSON_A, [SOURCE_A])]))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    _set_states(hass, {PERSON_A: ("home", None), SOURCE_A: ("unavailable", None), PERSON_B: ("not_home", None)})
    blocks = _morning_and_midday(now)

    assert await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now) is blocks
    assert (
        await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": "piece_sans_reveil"}, blocks, now=now)
        is blocks
    )


def test_departure10_removal_gives_eco_on_heat_and_cool_and_keeps_priorities(hass):
    """Critere 10 (A24) : retrait -> eco ou extinction des deux cotes ; override et vacances priment."""
    from custom_components.roommind.utils.schedule_utils import make_target_resolver

    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    blocks = _morning_and_midday(now)
    removed = logic.remove_morning_block(blocks, now=now, window_start_minutes=240, window_end_minutes=660)
    room = {"comfort_heat": 21.0, "comfort_cool": 24.0, "eco_heat": 16.0, "eco_cool": 28.0}
    ts = now.timestamp()

    eco = make_target_resolver(removed, room, {})(ts)
    assert (eco.heat, eco.cool) == (16.0, 28.0)

    turned_off = make_target_resolver(removed, room, {"schedule_off_action": "off"})(ts)
    assert (turned_off.heat, turned_off.cool) == (None, None)

    overridden = make_target_resolver(
        removed, {**room, "override_until": ts + 3600, "override_heat": 22.0, "override_cool": 20.0}, {}
    )(ts)
    assert (overridden.heat, overridden.cool) == (22.0, 20.0)

    vacation = make_target_resolver(removed, room, {"vacation_until": ts + 3600, "vacation_temp": 17.0})(ts)
    assert vacation.heat == 17.0


@pytest.mark.asyncio
@pytest.mark.freeze_time("2026-06-01 08:00:00", tz_offset=0)
@pytest.mark.parametrize(
    ("off_action", "expected_temp", "expected_force_off"),
    [("eco", 15.0, False), ("off", None, True)],
)
async def test_departure10_coordinator_h3_h4_with_schedule_entity_on(
    hass, fork_store, mock_config_entry, off_action, expected_temp, expected_force_off
):
    """Critere 10 : H3+H4 via le coordinateur, entite schedule encore 'on' -> eco ou extinction."""
    from tests.conftest import make_mock_states_get
    from tests.coordinator.conftest import SAMPLE_ROOM, _create_coordinator, _make_store_mock

    area = "living_room_abc12345"
    room = {
        **SAMPLE_ROOM,
        "area_id": area,
        "climate_mode": "heat_only",
        "comfort_heat": 20.0,
        "comfort_temp": 20.0,
        "eco_heat": 15.0,
        "eco_temp": 15.0,
    }
    main_store = _make_store_mock({area: room}, settings={"schedule_off_action": off_action})
    hass.data = {DOMAIN: {"store": main_store, "fork": fork_store}}
    await fork_store.async_set_section(
        SECTION_WAKE,
        {
            "rooms": {
                area: {
                    "persons": _two_persons(),
                    "window_start": "04:00:00",
                    "window_end": "11:00:00",
                    "min_comfort_minutes": 60,
                }
            }
        },
    )
    await fork_store.async_remember_wakeup(PERSON_B, dt_util.now().date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))

    schedule_data = {
        day: [
            {"from": "06:00:00", "to": "10:00:00", "data": {"heat_temperature": 21.0}},
            {"from": "10:00:00", "to": "12:00:00", "data": {"heat_temperature": 20.0}},
        ]
        for day in logic.WEEKDAYS
    }

    async def get_schedule(domain, service, data=None, **kwargs):
        if domain == "schedule" and service == "get_schedule":
            entity_id = (data or {}).get("entity_id", "")
            return {entity_id: schedule_data}
        return None

    hass.services.async_call = AsyncMock(side_effect=get_schedule)
    hass.states.get = MagicMock(
        side_effect=make_mock_states_get(
            temp="22.0",
            schedule_state="on",
            schedule_attrs={},
            person_states={PERSON_A: "home", PERSON_B: "not_home"},
            extra={SOURCE_A: ("unavailable", None), SOURCE_B: ("2026-06-02T06:24:00+00:00", None)},
        )
    )

    coordinator = _create_coordinator(hass, mock_config_entry)
    result = await coordinator._async_update_data()

    room_state = result["rooms"][area]
    assert room_state["target_temp"] == expected_temp
    assert room_state["force_off"] is expected_force_off


def test_departure11_no_preheat_to_removed_block_but_next_block_kept(hass):
    """Critere 11 : sur le chemin reel de prechauffage, pas de montee vers le bloc retire."""
    from custom_components.roommind.control.mpc_controller import MODE_HEATING, MODE_IDLE
    from custom_components.roommind.control.mpc_optimizer import MPCOptimizer, preheat_lead_blocks
    from custom_components.roommind.control.thermal_model import RCModel
    from custom_components.roommind.utils.schedule_utils import make_preheat_lead_resolver, make_target_resolver

    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    blocks = _morning_and_midday(now)
    for block in blocks[_day(now)]:
        block["data"]["preheat"] = True
    removed = logic.remove_morning_block(blocks, now=now, window_start_minutes=240, window_end_minutes=660)
    room = {"comfort_heat": 21.0, "eco_heat": 16.0, "preheat_enabled": True}
    model = RCModel(C=1.0, U=0.014, Q_heat=0.56, Q_cool=4.0)
    dt_minutes = 5
    start = now.timestamp()

    def _plan(schedule_blocks: dict, horizon: int):
        target = make_target_resolver(schedule_blocks, room, {})
        lead = make_preheat_lead_resolver(schedule_blocks, room)
        assert lead is not None
        heat_series = [target(start + i * dt_minutes * 60).heat for i in range(horizon)]
        lead_blocks = [preheat_lead_blocks(lead(start + i * dt_minutes * 60), dt_minutes) for i in range(horizon)]
        optimizer = MPCOptimizer(model, can_heat=True, can_cool=False, preheat_lead_blocks=lead_blocks)
        plan = optimizer.optimize(
            T_room=17.0,
            T_outdoor_series=[0.0] * horizon,
            heat_target_series=[t if t is not None else 16.0 for t in heat_series],
            dt_minutes=dt_minutes,
        )
        return heat_series, plan

    # Horizon court (08:00 -> 09:40), avant le bloc suivant : rien ne doit prechauffer
    # vers le bloc du matin retire.
    heat_removed, plan_removed = _plan(removed, horizon=20)
    assert heat_removed[0] == 16.0  # cible eco des le matin, pas 21
    assert plan_removed.actions[0] == MODE_IDLE
    assert MODE_HEATING not in plan_removed.actions

    # Preuve negative : sans le retrait, la cible est le confort 21 et la piece chauffe.
    heat_original, plan_original = _plan(blocks, horizon=20)
    assert heat_original[0] == 21.0
    assert plan_original.actions[0] == MODE_HEATING

    # Horizon long jusqu'a 12:00 : le bloc suivant reste permis et peut prechauffer.
    heat_next, plan_next = _plan(removed, horizon=48)
    assert all(t == 16.0 for t in heat_next[:24])  # 08:00 -> 10:00 eco
    assert heat_next[24] == 20.0  # bloc suivant 10:00-12:00
    assert MODE_HEATING in plan_next.actions


@pytest.mark.asyncio
async def test_departure12_cache_untouched_and_neutral_on_error(hass, fork_store, caplog):
    """Critere 12 (S9, S14, S20) : cache jamais mute, log neutre, erreur -> planning inchange."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    _attach(hass, await _configure(fork_store, _two_persons()))
    await fork_store.async_remember_wakeup(PERSON_B, now.date(), datetime(2026, 6, 1, 6, 24, tzinfo=UTC))
    _set_states(
        hass,
        {
            PERSON_A: ("home", None),
            SOURCE_A: ("unavailable", None),
            PERSON_B: ("not_home", None),
            SOURCE_B: ("2026-06-02T06:24:00+00:00", None),
        },
    )
    blocks = _morning_and_midday(now)

    await wake_adapter.async_adjust_schedule_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert len(blocks[_day(now)]) == 2
    assert blocks[_day(now)][0]["from"] == "06:00:00"
    assert "personne_a" not in caplog.text and "06:24" not in caplog.text

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    with patch("custom_components.roommind.fork.wake._evaluate_room", new=_boom):
        result = await facade_adjust_blocks(hass, {"area_id": AREA}, blocks, now=now)

    assert result is blocks


def test_departure_logic_helpers_decide_and_detect():
    """Couverture des fonctions pures : decisions et detection du retrait."""
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    wake = datetime(2026, 6, 1, 6, 24, tzinfo=UTC)
    kwargs = dict(now=now, window_start_minutes=240, window_end_minutes=660)

    assert logic.decide_room_wake(None, [], **kwargs).action == logic.ACTION_NONE
    assert logic.decide_room_wake(wake, [], **kwargs).action == logic.ACTION_WAKE
    out_of_window = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    assert logic.decide_room_wake(None, [out_of_window], **kwargs).action == logic.ACTION_NONE
    naive = datetime(2026, 6, 1, 6, 24)  # retenu sans fuseau : ignore
    assert logic.decide_room_wake(None, [naive], **kwargs).action == logic.ACTION_NONE
    another_day = datetime(2026, 5, 31, 6, 24, tzinfo=UTC)  # retenu d'hier : ignore
    assert logic.decide_room_wake(None, [another_day], **kwargs).action == logic.ACTION_NONE
    assert logic.decide_room_wake(None, [wake], **kwargs).action == logic.ACTION_REMOVE

    blocks = _morning_and_midday(now)
    removed = logic.remove_morning_block(blocks, **kwargs)
    assert logic.morning_block_removed(removed, **kwargs) is True
    assert logic.morning_block_removed(blocks, **kwargs) is False
    assert logic.morning_block_removed("bad", **kwargs) is False
    assert logic.remove_morning_block("bad", **kwargs) == "bad"
    assert (
        logic.apply_decision_to_schedule(
            logic.WakeDecision(logic.ACTION_NONE), blocks, **kwargs, min_comfort_minutes=60
        )
        is blocks
    )


def test_departure_decision_matches_blocks_for_removal_and_wake():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    wake = datetime(2026, 6, 1, 6, 24, tzinfo=UTC)
    kwargs = dict(now=now, window_start_minutes=240, window_end_minutes=660)
    blocks = _morning_and_midday(now)
    removed = logic.remove_morning_block(blocks, **kwargs)

    assert logic.decision_matches_blocks(logic.WakeDecision(logic.ACTION_REMOVE), removed, **kwargs) is True
    assert logic.decision_matches_blocks(logic.WakeDecision(logic.ACTION_REMOVE), blocks, **kwargs) is False
    assert logic.decision_matches_blocks(logic.WakeDecision(logic.ACTION_WAKE, wake), blocks, **kwargs) is False
    assert logic.decision_matches_blocks(logic.WakeDecision(logic.ACTION_NONE), blocks, **kwargs) is False


def test_departure_removal_detection_handles_empty_active_and_bad_days():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    kwargs = dict(now=now, window_start_minutes=240, window_end_minutes=660)

    assert logic.morning_block_removed({_day(now): []}, **kwargs) is True
    assert logic.morning_block_removed({_day(now): "bad"}, **kwargs) is False
    assert logic.remove_morning_block({_day(now): "bad"}, **kwargs)[_day(now)] == "bad"
    # Bloc hors fenetre encore actif : le creneau du matin reste a decider, pas de forcage.
    active_outside = {_day(now): [None, {"from": "03:00:00", "to": "09:00:00"}]}
    assert logic.morning_block_removed(active_outside, **kwargs) is False
