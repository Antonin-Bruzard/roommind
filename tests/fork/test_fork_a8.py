"""A8 : fork non configure = comportement identique a l'amont."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import custom_components.roommind.fork as fork_facade
from custom_components.roommind import binary_sensor, sensor, switch
from custom_components.roommind.const import DOMAIN
from custom_components.roommind.control.mpc_controller import clear_command_cache
from custom_components.roommind.fork import (
    async_adjust_room,
    async_adjust_schedule_blocks,
    async_setup_entities,
    async_setup_entry,
    resolve_schedule_block_state,
)
from custom_components.roommind.fork.store import ForkStore
from tests.coordinator.conftest import (
    SAMPLE_ROOM,
    _create_coordinator,
    _make_store_mock,
    make_mock_states_get,
)

ROOM_ID = SAMPLE_ROOM["area_id"]


async def _configured_fork(hass):
    """Put a configured fork store in ``hass.data`` so the facade runs its adapters."""
    from custom_components.roommind.fork.store import FORK_DATA_KEY, SECTION_WAKE

    fork_store = ForkStore(hass)
    fork_store._store = AsyncMock()
    fork_store._store.async_load = AsyncMock(return_value=None)
    fork_store._store.async_save = AsyncMock()
    await fork_store.async_load()
    await fork_store.async_set_section(
        SECTION_WAKE,
        {
            "rooms": {
                "piece_exemple": {
                    "persons": [{"person_entity": "person.alice", "sources": ["sensor.alice_next_alarm"]}]
                }
            }
        },
    )
    hass.data.setdefault(DOMAIN, {})[FORK_DATA_KEY] = fork_store


# ---------------------------------------------------------------------------
# H2/H3 : copies, repli sur erreur
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adjust_room_passes_copies_and_returns_adapter_result(hass):
    await _configured_fork(hass)
    room = {"area_id": "piece_exemple", "comfort_heat": 20.0}
    settings = {"control_mode": "mpc"}

    async def _mutating_adapter(hass, room, settings, *, now=None):
        room["mutated"] = True
        settings["mutated"] = True
        return room, settings

    with patch("custom_components.roommind.fork.guest.async_adjust_room", new=_mutating_adapter):
        adjusted_room, adjusted_settings = await async_adjust_room(hass, room, settings)

    assert "mutated" not in room
    assert "mutated" not in settings
    assert adjusted_room["mutated"] is True
    assert adjusted_settings["mutated"] is True


@pytest.mark.asyncio
async def test_adjust_room_failure_falls_back(hass):
    await _configured_fork(hass)
    room = {"area_id": "piece_exemple"}
    settings = {"control_mode": "mpc"}

    async def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    with patch("custom_components.roommind.fork.guest.async_adjust_room", new=_boom):
        adjusted = await async_adjust_room(hass, room, settings)

    assert adjusted == (room, settings)


@pytest.mark.asyncio
async def test_adjust_schedule_blocks_passes_copy_and_returns_adapter_result(hass):
    await _configured_fork(hass)
    blocks = {"monday": [{"from": "04:00:00", "to": "05:00:00", "data": {"temperature": 20}}]}

    async def _mutating_adapter(hass, room, blocks, *, now=None):
        blocks["monday"].append({"injected": True})
        return blocks

    with patch("custom_components.roommind.fork.wake.async_adjust_schedule_blocks", new=_mutating_adapter):
        adjusted = await async_adjust_schedule_blocks(hass, {"area_id": "piece_exemple"}, blocks)

    assert len(blocks["monday"]) == 1
    assert len(adjusted["monday"]) == 2


@pytest.mark.asyncio
async def test_adjust_schedule_blocks_failure_falls_back(hass):
    await _configured_fork(hass)
    blocks = {"monday": []}

    async def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    with patch("custom_components.roommind.fork.wake.async_adjust_schedule_blocks", new=_boom):
        adjusted = await async_adjust_schedule_blocks(hass, {"area_id": "piece_exemple"}, blocks)

    assert adjusted is blocks


@pytest.mark.asyncio
async def test_resolve_block_state_uses_adapter(hass):
    await _configured_fork(hass)
    room = {"area_id": "piece_exemple"}
    with patch(
        "custom_components.roommind.fork.wake.resolve_schedule_block_state", return_value=(False, True)
    ) as adapter:
        result = resolve_schedule_block_state(hass, room, {"monday": []}, True, False, now=None)

    assert result == (False, True)
    adapter.assert_called_once()


@pytest.mark.asyncio
async def test_resolve_block_state_failure_falls_back(hass):
    await _configured_fork(hass)
    room = {"area_id": "piece_exemple"}
    with patch("custom_components.roommind.fork.wake.resolve_schedule_block_state", side_effect=RuntimeError("boom")):
        assert resolve_schedule_block_state(hass, room, None, True, False) == (True, False)


@pytest.mark.asyncio
async def test_resolve_block_state_short_circuits_when_unconfigured(hass):
    assert resolve_schedule_block_state(hass, {"area_id": "piece_exemple"}, None, True, False) == (True, False)


# ---------------------------------------------------------------------------
# H5 : rien ajoute, bonne plateforme appelee, liste identique a l'identite
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_setup_entities_ignores_unknown_platform(hass, mock_config_entry):
    add_entities = MagicMock()
    result = await async_setup_entities(hass, mock_config_entry, add_entities, "binary_sensor")
    assert result is None
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_setup_entities_failure_falls_back(hass, mock_config_entry):
    await _configured_fork(hass)
    add_entities = MagicMock()

    async def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    with patch("custom_components.roommind.fork.wake.async_setup_entities", new=_boom):
        await async_setup_entities(hass, mock_config_entry, add_entities, "sensor")

    add_entities.assert_not_called()


async def _collect_entities(module, hass, mock_config_entry, store):
    coordinator = MagicMock()
    coordinator.data = {"rooms": {}}
    hass.data[DOMAIN] = {mock_config_entry.entry_id: coordinator, "store": store}
    add_entities = MagicMock()

    with patch("custom_components.roommind.fork.async_setup_entities", new=AsyncMock()):
        await module.async_setup_entry(hass, mock_config_entry, add_entities)

    entities = add_entities.call_args[0][0] if add_entities.call_args else []
    return [(type(entity).__name__, entity.unique_id) for entity in entities]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module", "platform"),
    [
        (sensor, "sensor"),
        (switch, "switch"),
        (binary_sensor, "binary_sensor"),
    ],
)
async def test_entity_list_matches_identity_and_hook_is_called(hass, mock_config_entry, store, module, platform):
    """The upstream entity list is unchanged and H5 gets the right platform."""
    await store.async_load()
    await store.async_save_room("piece_exemple", {"thermostats": ["climate.trv1"]})

    reference = await _collect_entities(module, hass, mock_config_entry, store)

    coordinator = MagicMock()
    coordinator.data = {"rooms": {}}
    hass.data[DOMAIN] = {mock_config_entry.entry_id: coordinator, "store": store}
    add_entities = MagicMock()
    with patch("custom_components.roommind.fork.async_setup_entities", new=AsyncMock()) as hook:
        await module.async_setup_entry(hass, mock_config_entry, add_entities)

    actual_entities = add_entities.call_args[0][0] if add_entities.call_args else []
    actual = [(type(entity).__name__, entity.unique_id) for entity in actual_entities]

    assert actual == reference
    hook.assert_awaited_once()
    assert hook.await_args.args[3] == platform


# ---------------------------------------------------------------------------
# H1 : demarrage robuste
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_setup_entry_loads_store_and_registers_once(hass, mock_config_entry):
    hass.data = {}
    with (
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands") as register,
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
    ):
        unload = await async_setup_entry(hass, mock_config_entry)

    assert hass.data[DOMAIN]["fork"].is_configured() is False
    register.assert_called_once()
    unload()
    assert "fork" not in hass.data[DOMAIN]


@pytest.mark.asyncio
async def test_setup_entry_is_idempotent(hass, mock_config_entry):
    hass.data = {}
    with (
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands") as register,
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
    ):
        await async_setup_entry(hass, mock_config_entry)
        store = hass.data[DOMAIN]["fork"]
        await async_setup_entry(hass, mock_config_entry)

    assert hass.data[DOMAIN]["fork"] is store
    register.assert_called_once()


@pytest.mark.asyncio
async def test_setup_entry_store_failure_keeps_roommind_running(hass, mock_config_entry):
    hass.data = {}
    with (
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock(side_effect=RuntimeError)),
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands"),
    ):
        unload = await async_setup_entry(hass, mock_config_entry)

    assert "fork" not in hass.data[DOMAIN]
    unload()  # no-op and must not raise


@pytest.mark.asyncio
async def test_setup_entry_subsystem_failure_keeps_the_other(hass, mock_config_entry):
    hass.data = {}
    guest_unload = MagicMock()
    with (
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands"),
        patch("custom_components.roommind.fork.wake.async_start", new=AsyncMock(side_effect=RuntimeError)),
        patch("custom_components.roommind.fork.guest.async_start", new=AsyncMock(return_value=guest_unload)),
    ):
        unload = await async_setup_entry(hass, mock_config_entry)

    unload()
    guest_unload.assert_called_once()


# ---------------------------------------------------------------------------
# B4 : cycles de coordinateur reels, avec et sans store fork vide
# ---------------------------------------------------------------------------

_IDENTITY_ROOM = AsyncMock(side_effect=lambda hass, room, settings, *, now=None: (room, settings))
_IDENTITY_BLOCKS = AsyncMock(side_effect=lambda hass, room, blocks, *, now=None: blocks)
_IDENTITY_STATE = MagicMock(side_effect=lambda hass, room, blocks, unavailable, on, *, now=None: (unavailable, on))
_COMPARED_KEYS = (
    "target_temp",
    "heat_target",
    "cool_target",
    "mode",
    "device_setpoint",
    "override_active",
    "force_off",
    "active_schedule_index",
)


def _schedule_data():
    block = {
        "from": "00:00:00",
        "to": "23:59:59",
        "data": {"heat_temperature": 20.0, "cool_temperature": 25.0},
    }
    return {day: [block] for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")}


async def _run_cycle(hass, mock_config_entry, schedule_state, *, add_fork_store, identity_facade):
    store = _make_store_mock({ROOM_ID: SAMPLE_ROOM})
    hass.data = {DOMAIN: {"store": store}}
    hass.states.get = MagicMock(side_effect=make_mock_states_get(schedule_state=schedule_state, schedule_attrs={}))
    schedule = _schedule_data()

    async def _service_call(domain, service, data=None, **kwargs):
        if domain == "schedule" and service == "get_schedule":
            return {(data or {}).get("entity_id", ""): schedule}
        return None

    hass.services.async_call = AsyncMock(side_effect=_service_call)

    if add_fork_store:
        fork_store = ForkStore(hass)
        fork_store._store = AsyncMock()
        fork_store._store.async_load = AsyncMock(return_value=None)
        fork_store._store.async_save = AsyncMock()
        await fork_store.async_load()
        hass.data[DOMAIN]["fork"] = fork_store

    coordinator = _create_coordinator(hass, mock_config_entry)
    if identity_facade:
        with (
            patch("custom_components.roommind.fork.async_adjust_room", new=_IDENTITY_ROOM),
            patch("custom_components.roommind.fork.async_adjust_schedule_blocks", new=_IDENTITY_BLOCKS),
            patch("custom_components.roommind.fork.resolve_schedule_block_state", new=_IDENTITY_STATE),
        ):
            data = await coordinator._async_update_data()
    else:
        data = await coordinator._async_update_data()

    climate_calls = [
        (call.args, {k: v for k, v in call.kwargs.items() if k != "context"})
        for call in hass.services.async_call.call_args_list
        if call.args and call.args[0] == "climate"
    ]
    room = {key: data["rooms"][ROOM_ID][key] for key in _COMPARED_KEYS}
    return room, climate_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("schedule_state", ["on", "off", "unavailable"])
async def test_coordinator_cycle_is_identical_with_empty_fork_store(hass, mock_config_entry, schedule_state):
    baseline_room, baseline_calls = await _run_cycle(
        hass, mock_config_entry, schedule_state, add_fork_store=False, identity_facade=True
    )
    clear_command_cache()
    fork_room, fork_calls = await _run_cycle(
        hass, mock_config_entry, schedule_state, add_fork_store=True, identity_facade=False
    )

    assert fork_room == baseline_room
    assert fork_calls == baseline_calls


@pytest.mark.asyncio
async def test_coordinator_cycle_calls_h2_h3_h4(hass, mock_config_entry):
    store = _make_store_mock({ROOM_ID: SAMPLE_ROOM})
    hass.data = {DOMAIN: {"store": store}}
    await _configured_fork(hass)
    hass.states.get = MagicMock(side_effect=make_mock_states_get(schedule_state="on", schedule_attrs={}))
    hass.services.async_call = AsyncMock(return_value=None)

    coordinator = _create_coordinator(hass, mock_config_entry)
    with (
        patch("custom_components.roommind.fork.async_adjust_room", wraps=fork_facade.async_adjust_room) as h2,
        patch(
            "custom_components.roommind.fork.async_adjust_schedule_blocks",
            wraps=fork_facade.async_adjust_schedule_blocks,
        ) as h3,
        patch(
            "custom_components.roommind.fork.resolve_schedule_block_state",
            wraps=fork_facade.resolve_schedule_block_state,
        ) as h4,
    ):
        await coordinator._async_update_data()

    h2.assert_awaited_once()
    h3.assert_awaited_once()
    h4.assert_called_once()


@pytest.mark.asyncio
async def test_setup_entry_registration_failure_is_swallowed(hass, mock_config_entry):
    hass.data = {}
    with (
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
        patch(
            "custom_components.roommind.fork.websocket.async_register_fork_websocket_commands",
            side_effect=RuntimeError("boom"),
        ),
    ):
        unload = await async_setup_entry(hass, mock_config_entry)

    assert callable(unload)
    unload()


@pytest.mark.asyncio
async def test_setup_entry_unload_failure_is_swallowed(hass, mock_config_entry):
    hass.data = {}

    def _broken_unload():
        raise RuntimeError("boom")

    with (
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands"),
        patch("custom_components.roommind.fork.wake.async_start", new=AsyncMock(return_value=_broken_unload)),
    ):
        unload = await async_setup_entry(hass, mock_config_entry)

    unload()  # must not raise


@pytest.mark.asyncio
async def test_setup_entities_real_adapters_add_nothing_without_configuration(hass, mock_config_entry):
    """A8 : sans configuration du fork, aucune entite du fork n'est ajoutee."""
    add_entities = MagicMock()
    await async_setup_entities(hass, mock_config_entry, add_entities, "sensor")
    await async_setup_entities(hass, mock_config_entry, add_entities, "switch")
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_unconfigured_fork_does_not_copy(hass):
    """n1: without configuration the upstream objects are returned untouched, no copy."""
    room = {"area_id": "piece_exemple"}
    settings = {"control_mode": "mpc"}
    blocks = {"monday": []}
    with patch("custom_components.roommind.fork.copy.deepcopy") as deepcopy:
        assert await async_adjust_room(hass, room, settings) == (room, settings)
        assert await async_adjust_schedule_blocks(hass, room, blocks) is blocks
    deepcopy.assert_not_called()
