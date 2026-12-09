"""Tests du store du fork (schema, defauts, migrations, reveils retenus)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol

from custom_components.roommind.fork.store import (
    DEFAULT_MIN_COMFORT_MINUTES,
    DEFAULT_WINDOW_END,
    DEFAULT_WINDOW_START,
    SECTION_GUEST,
    SECTION_WAKE,
    default_config,
    migrate,
    validate_config,
    validate_section,
)

WAKE_ROOM = {
    "persons": [{"person_entity": "person.alice", "sources": ["sensor.alice_next_alarm"]}],
}


def _wake(**overrides):
    room = dict(WAKE_ROOM)
    room.update(overrides)
    return room


def test_default_config_values():
    config = default_config()
    assert config["version"] == 1
    assert config["wake"] == {"rooms": {}, "retained": {}}
    assert config["guest"] == {"guest_rooms": [], "guest_schedules": {}, "end_date": None}


def test_validate_config_applies_grid_defaults():
    config = validate_config({"wake": {"rooms": {"bureau": {}}}})
    room = config["wake"]["rooms"]["bureau"]
    assert room == {
        "persons": [],
        "window_start": DEFAULT_WINDOW_START,
        "window_end": DEFAULT_WINDOW_END,
        "min_comfort_minutes": DEFAULT_MIN_COMFORT_MINUTES,
    }


def test_validate_config_rejects_non_mapping():
    with pytest.raises(vol.Invalid):
        validate_config([])


def test_validate_section_unknown_section():
    with pytest.raises(vol.Invalid):
        validate_section("other", {})


@pytest.mark.parametrize(
    "person",
    [
        {"person_entity": "sensor.alice", "sources": []},
        {"person_entity": "person.alice", "sources": ["person.bob"]},
        {"person_entity": "person.alice", "sources": ["sensor.ok"], "extra": 1},
    ],
)
def test_wake_person_schema_is_strict(person):
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"bureau": {"persons": [person]}}})


def test_wake_rejects_duplicate_person():
    person = {"person_entity": "person.alice", "sources": []}
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"bureau": {"persons": [person, person]}}})


@pytest.mark.parametrize(
    "room",
    [
        {"window_start": "11:00", "window_end": "04:00"},
        {"window_start": "bad"},
        {"window_end": "24:00"},
        {"min_comfort_minutes": 0},
        {"min_comfort_minutes": 24 * 60 + 1},
        {"window_start": "04:00", "unexpected": True},
    ],
)
def test_wake_room_schema_is_strict(room):
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"bureau": room}})


def test_wake_rejects_invalid_area_id():
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"Bureau": {}}})


def test_guest_rejects_duplicate_room():
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_GUEST, {"guest_rooms": ["bureau", "bureau"]})


def test_guest_rejects_schedule_outside_guest_rooms():
    with pytest.raises(vol.Invalid):
        validate_section(
            SECTION_GUEST,
            {"guest_rooms": ["bureau"], "guest_schedules": {"salon": "schedule.guest"}},
        )


@pytest.mark.parametrize("schedule", ["sensor.not_a_schedule", "schedule.Bad"])
def test_guest_rejects_bad_schedule(schedule):
    with pytest.raises(vol.Invalid):
        validate_section(
            SECTION_GUEST,
            {"guest_rooms": ["bureau"], "guest_schedules": {"bureau": schedule}},
        )


@pytest.mark.parametrize("end_date", ["2026-13-01", "01/01/2026", 20260101])
def test_guest_rejects_bad_end_date(end_date):
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_GUEST, {"guest_rooms": [], "end_date": end_date})


def test_guest_accepts_end_date():
    config = validate_section(SECTION_GUEST, {"guest_rooms": [], "end_date": "2026-01-10"})
    assert config["end_date"] == "2026-01-10"


def test_retained_rejects_naive_timestamp():
    stored = {
        "wake": {
            "retained": {
                "person.alice": {"2026-01-01": "2026-01-01T05:50:00"},
            }
        }
    }
    with pytest.raises(vol.Invalid):
        validate_config(stored)


def test_retained_rejects_too_many_days():
    days = {f"2026-01-{day:02d}": "2026-01-01T05:50:00+00:00" for day in range(1, 10)}
    stored = {"wake": {"retained": {"person.alice": days}}}
    with pytest.raises(vol.Invalid):
        validate_config(stored)


def test_migrate_without_migrations_keeps_data():
    data = {"version": 0, "wake": {}, "guest": {}}
    assert migrate(data)["version"] == 0


@pytest.mark.asyncio
async def test_load_without_stored_data_uses_defaults(fork_store):
    await fork_store.async_load()
    assert fork_store.get_config()["wake"]["rooms"] == {}
    assert fork_store.is_configured() is False


@pytest.mark.asyncio
async def test_load_valid_data(fork_store):
    fork_store._store.async_load = AsyncMock(
        return_value={
            "version": 1,
            "wake": {"rooms": {"bureau": _wake()}, "retained": {}},
            "guest": {"guest_rooms": ["bureau"], "guest_schedules": {"bureau": "schedule.guest"}},
        }
    )
    await fork_store.async_load()
    assert fork_store.is_configured() is True
    assert fork_store.get_wake_room("bureau")["persons"][0]["person_entity"] == "person.alice"


@pytest.mark.asyncio
async def test_load_invalid_data_falls_back_to_defaults(fork_store, caplog):
    fork_store._store.async_load = AsyncMock(return_value={"wake": {"rooms": "not-a-dict"}})
    await fork_store.async_load()
    assert fork_store.is_configured() is False
    assert "invalid" in caplog.text


def test_get_config_hides_retained(fork_store):
    config = fork_store.get_config()
    assert "retained" not in config["wake"]


def test_getters_return_copies(fork_store):
    fork_store._data["wake"]["rooms"]["bureau"] = _wake()
    room = fork_store.get_wake_room("bureau")
    room["persons"].clear()
    assert fork_store.get_wake_room("bureau")["persons"]


def test_get_wake_room_missing(fork_store):
    assert fork_store.get_wake_room("nowhere") is None


@pytest.mark.asyncio
async def test_set_wake_section_preserves_retained(fork_store):
    day = date(2026, 1, 1)
    await fork_store.async_remember_wakeup("person.alice", day, datetime(2026, 1, 1, 5, 50, tzinfo=UTC))
    fork_store._store.async_save.reset_mock()

    result = await fork_store.async_set_section(SECTION_WAKE, {"rooms": {"bureau": _wake()}})

    assert result["wake"]["rooms"]["bureau"]["min_comfort_minutes"] == DEFAULT_MIN_COMFORT_MINUTES
    assert fork_store.get_retained_wakeup("person.alice", day) == "2026-01-01T05:50:00+00:00"
    fork_store._store.async_save.assert_awaited_once()


@pytest.mark.asyncio
async def test_set_guest_section(fork_store):
    result = await fork_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": ["bureau"], "guest_schedules": {"bureau": "schedule.guest"}, "end_date": "2026-01-10"},
    )
    assert result["guest"]["guest_rooms"] == ["bureau"]
    assert result["guest"]["end_date"] == "2026-01-10"


@pytest.mark.asyncio
async def test_set_section_rejects_invalid(fork_store):
    with pytest.raises(vol.Invalid):
        await fork_store.async_set_section(SECTION_WAKE, {"rooms": {"bureau": {"min_comfort_minutes": 0}}})


@pytest.mark.asyncio
async def test_remember_wakeup_prunes_old_days(fork_store):
    start = date(2026, 1, 1)
    for offset in range(10):
        day = start + timedelta(days=offset)
        await fork_store.async_remember_wakeup("person.alice", day, datetime(2026, 1, 1, 5, 50, tzinfo=UTC))
    retained = fork_store._data["wake"]["retained"]["person.alice"]
    assert len(retained) == 7
    assert start.isoformat() not in retained


@pytest.mark.asyncio
async def test_remember_wakeup_rejects_naive_time(fork_store):
    with pytest.raises(vol.Invalid):
        await fork_store.async_remember_wakeup("person.alice", date(2026, 1, 1), datetime(2026, 1, 1, 5, 50))


@pytest.mark.asyncio
async def test_remember_wakeup_rejects_bad_person(fork_store):
    with pytest.raises(vol.Invalid):
        await fork_store.async_remember_wakeup(
            "sensor.alice", date(2026, 1, 1), datetime(2026, 1, 1, 5, 50, tzinfo=UTC)
        )


def test_retained_missing_person(fork_store):
    assert fork_store.get_retained_wakeup("person.bob", "2026-01-01") is None


@pytest.mark.parametrize("value", [123, "not-a-date", "2026-01-01T05:50:00+00:00"])
def test_timestamp_rejects_bad_values(value):
    stored = {"wake": {"retained": {"person.alice": {"2026-01-01": value}}}}
    if value == "2026-01-01T05:50:00+00:00":
        assert validate_config(stored)["wake"]["retained"]["person.alice"]["2026-01-01"] == value
    else:
        with pytest.raises(vol.Invalid):
            validate_config(stored)


@pytest.mark.parametrize("retained", ["bad", {"person.alice": "bad"}])
def test_retained_rejects_bad_shapes(retained):
    with pytest.raises(vol.Invalid):
        validate_config({"wake": {"retained": retained}})


def test_retained_rejects_too_many_persons():
    retained = {f"person.p{i}": {} for i in range(101)}
    with pytest.raises(vol.Invalid):
        validate_config({"wake": {"retained": retained}})


def test_migrate_runs_registered_migration(monkeypatch):
    from custom_components.roommind.fork import store as store_module

    monkeypatch.setitem(store_module._MIGRATIONS, 0, lambda data: {**data, "migrated": True})
    result = migrate({"version": 0})
    assert result["version"] == 1
    assert result["migrated"] is True
