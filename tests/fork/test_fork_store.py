"""Tests du store du fork (schema, defauts, migrations, reveils retenus)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol

from custom_components.roommind.fork.store import (
    DEFAULT_MIN_COMFORT_MINUTES,
    DEFAULT_WINDOW_END,
    DEFAULT_WINDOW_START,
    MAX_WAKE_ROOMS,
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


def _future_date() -> str:
    return (date.today() + timedelta(days=30)).isoformat()


def test_default_config_values():
    config = default_config()
    assert config["wake"] == {"rooms": {}, "retained": {}}
    assert config["guest"] == {"guest_rooms": [], "guest_schedules": {}, "end_date": None}


def test_validate_config_applies_grid_defaults():
    config = validate_config({"wake": {"rooms": {"piece_exemple": {}}}})
    room = config["wake"]["rooms"]["piece_exemple"]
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
        {"person_entity": "sensor.alice", "sources": ["sensor.ok"]},
        {"person_entity": "person.alice", "sources": []},
        {"person_entity": "person.alice", "sources": ["person.bob"]},
        {"person_entity": "person.alice", "sources": ["sensor.ok", "sensor.ok"]},
        {"person_entity": "person.alice", "sources": ["sensor.ok"], "extra": 1},
    ],
)
def test_wake_person_schema_is_strict(person):
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"piece_exemple": {"persons": [person]}}})


def test_wake_rejects_duplicate_person():
    person = {"person_entity": "person.alice", "sources": ["sensor.alice_next_alarm"]}
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"piece_exemple": {"persons": [person, person]}}})


@pytest.mark.parametrize(
    "room",
    [
        {"window_start": "11:00", "window_end": "04:00"},
        {"window_start": "bad"},
        {"window_end": "24:00"},
        {"min_comfort_minutes": 0},
        {"min_comfort_minutes": 14},
        {"min_comfort_minutes": 241},
        {"min_comfort_minutes": True},
        {"min_comfort_minutes": "60"},
        {"min_comfort_minutes": 60.9},
        {"min_comfort_minutes": float("inf")},
        {"window_start": "04:00", "unexpected": True},
    ],
)
def test_wake_room_schema_is_strict(room):
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"piece_exemple": room}})


def test_wake_rejects_invalid_area_id():
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_WAKE, {"rooms": {"PieceExemple": {}}})


def test_guest_rejects_duplicate_room():
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_GUEST, {"guest_rooms": ["piece_invites", "piece_invites"]})


def test_guest_rejects_schedule_outside_guest_rooms():
    with pytest.raises(vol.Invalid):
        validate_section(
            SECTION_GUEST,
            {"guest_rooms": ["piece_invites"], "guest_schedules": {"piece_exemple": "schedule.guest"}},
        )


@pytest.mark.parametrize("schedule", ["sensor.not_a_schedule", "schedule.Bad"])
def test_guest_rejects_bad_schedule(schedule):
    with pytest.raises(vol.Invalid):
        validate_section(
            SECTION_GUEST,
            {"guest_rooms": ["piece_invites"], "guest_schedules": {"piece_invites": schedule}},
        )


@pytest.mark.parametrize("end_date", ["2026-13-01", "01/01/2026", 20260101])
def test_guest_rejects_bad_end_date(end_date):
    with pytest.raises(vol.Invalid):
        validate_section(SECTION_GUEST, {"guest_rooms": [], "end_date": end_date})


def test_guest_accepts_future_end_date():
    future = _future_date()
    config = validate_section(SECTION_GUEST, {"guest_rooms": [], "end_date": future})
    assert config["end_date"] == future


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
    data = {"wake": {"rooms": {}}, "guest": {}}
    assert migrate(data, source_version=0) == data


@pytest.mark.asyncio
async def test_load_without_stored_data_uses_defaults(fork_store):
    await fork_store.async_load()
    assert fork_store.get_config()["wake"]["rooms"] == {}
    assert fork_store.is_configured() is False


@pytest.mark.asyncio
async def test_load_valid_data(fork_store):
    fork_store._store.async_load = AsyncMock(
        return_value={
            "wake": {"rooms": {"piece_exemple": _wake()}, "retained": {}},
            "guest": {"guest_rooms": ["piece_invites"], "guest_schedules": {"piece_invites": "schedule.guest"}},
        }
    )
    await fork_store.async_load()
    assert fork_store.is_configured() is True
    assert fork_store.get_wake_room("piece_exemple")["persons"][0]["person_entity"] == "person.alice"


@pytest.mark.asyncio
async def test_load_clamps_out_of_range_min_comfort(fork_store):
    fork_store._store.async_load = AsyncMock(
        return_value={
            "wake": {
                "rooms": {
                    "piece_exemple": _wake(min_comfort_minutes=5),
                    "piece_invites": _wake(min_comfort_minutes=1000),
                    "piece_autre": _wake(min_comfort_minutes=90),
                    "piece_texte": _wake(min_comfort_minutes="x"),
                    "piece_vide": "x",
                },
                "retained": {},
            },
        }
    )
    await fork_store.async_load()
    # an invalid value keeps the section on defaults; the in-range ones are only clamped
    assert fork_store.is_configured() is False
    fork_store._store.async_load = AsyncMock(
        return_value={
            "wake": {
                "rooms": {
                    "piece_exemple": _wake(min_comfort_minutes=5),
                    "piece_invites": _wake(min_comfort_minutes=1000),
                    "piece_autre": _wake(min_comfort_minutes=90),
                },
                "retained": {},
            },
        }
    )
    await fork_store.async_load()
    rooms = fork_store.get_config()["wake"]["rooms"]
    assert rooms["piece_exemple"]["min_comfort_minutes"] == 15
    assert rooms["piece_invites"]["min_comfort_minutes"] == 240
    assert rooms["piece_autre"]["min_comfort_minutes"] == 90
    assert rooms["piece_exemple"]["persons"][0]["person_entity"] == "person.alice"


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [[], "x", 42, {"version": None}])
async def test_load_non_dict_or_bad_version_uses_defaults(fork_store, stored):
    fork_store._store.async_load = AsyncMock(return_value=stored)
    await fork_store.async_load()
    assert fork_store.is_configured() is False


@pytest.mark.asyncio
async def test_load_store_exception_uses_defaults(fork_store):
    fork_store._store.async_load = AsyncMock(side_effect=NotImplementedError)
    await fork_store.async_load()
    assert fork_store.is_configured() is False


@pytest.mark.asyncio
async def test_load_invalid_section_falls_back_per_section(fork_store, caplog):
    fork_store._store.async_load = AsyncMock(
        return_value={"wake": {"rooms": {"piece_exemple": _wake()}}, "guest": "not-a-dict"}
    )
    await fork_store.async_load()
    # The valid wake section survives; only the broken guest section resets.
    assert fork_store.get_wake_room("piece_exemple") is not None
    assert fork_store.get_guest()["guest_rooms"] == []
    assert "invalid" in caplog.text


@pytest.mark.asyncio
async def test_ha_store_migration_is_used(hass, tmp_path, monkeypatch):
    """A real HA Store calls ``_async_migrate_func`` when the file version is older."""
    from custom_components.roommind.fork import store as store_module

    monkeypatch.setattr(store_module, "STORAGE_VERSION", 2)
    monkeypatch.setitem(
        store_module._MIGRATIONS,
        1,
        lambda data: {"wake": {"rooms": {"piece_exemple": _wake()}, "retained": {}}, "guest": data.get("guest", {})},
    )
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))
    storage = tmp_path / ".storage"
    storage.mkdir()
    (storage / store_module.STORAGE_KEY).write_text(
        json.dumps(
            {
                "version": 1,
                "minor_version": 1,
                "key": store_module.STORAGE_KEY,
                "data": {"wake": {"rooms": {}}, "guest": {}},
            }
        )
    )

    store = store_module.ForkStore(hass)
    await store.async_load()

    assert store.get_wake_room("piece_exemple") is not None


@pytest.mark.asyncio
async def test_ha_store_newer_version_uses_defaults(hass, tmp_path):
    """A file written by a newer code is refused quietly, not raised."""
    from custom_components.roommind.fork import store as store_module

    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))
    storage = tmp_path / ".storage"
    storage.mkdir()
    (storage / store_module.STORAGE_KEY).write_text(
        json.dumps(
            {
                "version": 99,
                "minor_version": 1,
                "key": store_module.STORAGE_KEY,
                "data": {"wake": {"rooms": {"piece_exemple": _wake()}}, "guest": {}},
            }
        )
    )

    store = store_module.ForkStore(hass)
    await store.async_load()

    assert store.is_configured() is False


def test_get_config_hides_retained(fork_store):
    config = fork_store.get_config()
    assert "retained" not in config["wake"]


def test_getters_return_copies(fork_store):
    fork_store._data["wake"]["rooms"]["piece_exemple"] = _wake()
    room = fork_store.get_wake_room("piece_exemple")
    room["persons"].clear()
    assert fork_store.get_wake_room("piece_exemple")["persons"]


def test_get_wake_room_missing(fork_store):
    assert fork_store.get_wake_room("nowhere") is None


@pytest.mark.asyncio
async def test_set_wake_section_preserves_retained(fork_store):
    day = date(2026, 1, 1)
    await fork_store.async_remember_wakeup("person.alice", day, datetime(2026, 1, 1, 5, 50, tzinfo=UTC))
    fork_store._store.async_save.reset_mock()

    result = await fork_store.async_set_section(SECTION_WAKE, {"rooms": {"piece_exemple": _wake()}})

    assert result["wake"]["rooms"]["piece_exemple"]["min_comfort_minutes"] == DEFAULT_MIN_COMFORT_MINUTES
    assert fork_store.get_retained_wakeup("person.alice", day) == "2026-01-01T05:50:00+00:00"
    fork_store._store.async_save.assert_awaited_once()


@pytest.mark.asyncio
async def test_set_wake_section_purges_retained_of_removed_persons(fork_store):
    day = date(2026, 1, 1)
    wake_time = datetime(2026, 1, 1, 5, 50, tzinfo=UTC)
    await fork_store.async_remember_wakeup("person.alice", day, wake_time)
    await fork_store.async_remember_wakeup("person.bob", day, wake_time)

    await fork_store.async_set_section(SECTION_WAKE, {"rooms": {"piece_exemple": _wake()}})

    assert fork_store.get_retained_wakeup("person.alice", day) is not None
    assert fork_store.get_retained_wakeup("person.bob", day) is None


@pytest.mark.asyncio
async def test_load_preserves_past_guest_end_date(fork_store):
    fork_store._store.async_load = AsyncMock(
        return_value={
            "wake": {"rooms": {}, "retained": {}},
            "guest": {
                "guest_rooms": ["piece_invites"],
                "guest_schedules": {"piece_invites": "schedule.guest"},
                "end_date": "2000-01-01",
            },
        }
    )
    await fork_store.async_load()

    guest = fork_store.get_guest()
    assert guest["guest_rooms"] == ["piece_invites"]
    assert guest["end_date"] == "2000-01-01"


@pytest.mark.asyncio
async def test_set_guest_section(fork_store):
    future = _future_date()
    result = await fork_store.async_set_section(
        SECTION_GUEST,
        {"guest_rooms": ["piece_invites"], "guest_schedules": {"piece_invites": "schedule.guest"}, "end_date": future},
    )
    assert result["guest"]["guest_rooms"] == ["piece_invites"]
    assert result["guest"]["end_date"] == future


@pytest.mark.asyncio
async def test_set_section_rejects_invalid(fork_store):
    with pytest.raises(vol.Invalid):
        await fork_store.async_set_section(SECTION_WAKE, {"rooms": {"piece_exemple": {"min_comfort_minutes": 0}}})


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
async def test_remember_wakeup_caps_person_count(fork_store):
    fork_store._data["wake"]["retained"] = {f"person.p{i}": {} for i in range(MAX_WAKE_ROOMS)}
    with pytest.raises(vol.Invalid):
        await fork_store.async_remember_wakeup(
            "person.alice", date(2026, 1, 1), datetime(2026, 1, 1, 5, 50, tzinfo=UTC)
        )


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
    result = migrate({"wake": {}}, source_version=0)
    assert result["migrated"] is True


@pytest.mark.asyncio
async def test_migrate_func_rejects_invalid_version(hass):
    from custom_components.roommind.fork import store as store_module

    storage = store_module._ForkStorage(hass, 1, "roommind_fork_test")
    assert await storage._async_migrate_func(None, 1, {}) == default_config()


@pytest.mark.asyncio
async def test_migrate_func_swallows_migration_error(hass, monkeypatch):
    from custom_components.roommind.fork import store as store_module

    monkeypatch.setattr(store_module, "STORAGE_VERSION", 2)
    monkeypatch.setitem(store_module._MIGRATIONS, 1, lambda data: (_ for _ in ()).throw(RuntimeError("boom")))
    storage = store_module._ForkStorage(hass, 2, "roommind_fork_test")
    assert await storage._async_migrate_func(1, 1, {}) == default_config()


def test_load_sections_rejects_non_mapping():
    from custom_components.roommind.fork import store as store_module

    with pytest.raises(vol.Invalid):
        store_module._load_sections([])
