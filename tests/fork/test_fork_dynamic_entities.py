"""Entites du fork ajoutees ou retirees sans rechargement (H5, config/set)."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.roommind.const import DOMAIN
from custom_components.roommind.fork import ENTITY_CALLBACKS_KEY
from custom_components.roommind.fork import async_setup_entities as facade_setup_entities
from custom_components.roommind.fork import async_setup_entry as facade_setup_entry
from custom_components.roommind.fork import guest as guest_adapter
from custom_components.roommind.fork import wake as wake_adapter
from custom_components.roommind.fork.guest import (
    GUEST_MODE_ENTITY_ID,
    GUEST_MODE_UNIQUE_ID,
    RoomMindGuestModeSwitch,
)
from custom_components.roommind.fork.store import FORK_DATA_KEY, PENDING_ENTITIES_KEY, SECTION_WAKE
from custom_components.roommind.fork.wake import RoomMindWakeSensor

AREA = "piece_exemple"
PERSON_A = "person.personne_a"
SOURCE_A = "sensor.personne_a_next_alarm"
WAKE_UNIQUE_ID = "roommindfork_wake_personne_a"


class _FakeRegistry:
    """Registre minimal identifie par ``unique_id``, comme le vrai registre."""

    def __init__(self, entries: list[SimpleNamespace] | None = None) -> None:
        self.entities = {entry.entity_id: entry for entry in entries or []}
        self.removed: list[str] = []

    def async_get_entity_id(self, domain: str, platform: str, unique_id: str) -> str | None:
        for entry in self.entities.values():
            if entry.domain == domain and entry.platform == platform and entry.unique_id == unique_id:
                return entry.entity_id
        return None

    def async_remove(self, entity_id: str) -> None:
        self.removed.append(entity_id)
        self.entities.pop(entity_id, None)


def _entry(entity_id: str, unique_id: str, domain: str = "sensor", platform: str = DOMAIN) -> SimpleNamespace:
    return SimpleNamespace(entity_id=entity_id, unique_id=unique_id, domain=domain, platform=platform)


class _Handle:
    def when(self) -> float:
        return time.monotonic() + 10

    def cancel(self) -> None:
        return None


async def _real_registry(hass) -> er.EntityRegistry:
    """Vrai registre HA, charge, utilisable avec le hass mocke des tests."""
    hass.loop.call_at = MagicMock(return_value=_Handle())
    hass.loop.time = MagicMock(return_value=time.monotonic())
    registry = er.async_get(hass)
    await registry.async_load()
    return registry


def _attach(hass, store) -> None:
    hass.data.setdefault(DOMAIN, {})[FORK_DATA_KEY] = store


def _save_callback(hass, platform: str, add_entities: MagicMock) -> None:
    hass.data.setdefault(DOMAIN, {}).setdefault(ENTITY_CALLBACKS_KEY, {})[platform] = add_entities


async def _configure_wake(store, persons: list[str]) -> None:
    await store.async_set_section(
        SECTION_WAKE,
        {"rooms": {AREA: {"persons": [{"person_entity": person, "sources": [SOURCE_A]} for person in persons]}}},
    )


async def _clear_wake(store) -> None:
    await store.async_set_section(SECTION_WAKE, {"rooms": {}})


# ---------------------------------------------------------------------------
# H5 garde le callback meme avant configuration, et le vide au dechargement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["sensor", "switch"])
async def test_h5_keeps_the_platform_callback_before_configuration(hass, mock_config_entry, platform):
    add_entities = MagicMock()
    await facade_setup_entities(hass, mock_config_entry, add_entities, platform)

    assert hass.data[DOMAIN][ENTITY_CALLBACKS_KEY][platform] is add_entities
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_unload_clears_the_stored_callback_and_pending(hass, mock_config_entry):
    with (
        patch("custom_components.roommind.fork.store.ForkStore.async_load", new=AsyncMock()),
        patch("custom_components.roommind.fork.websocket.async_register_fork_websocket_commands"),
    ):
        unload = await facade_setup_entry(hass, mock_config_entry)

    add_entities = MagicMock()
    await facade_setup_entities(hass, mock_config_entry, add_entities, "sensor")
    assert ENTITY_CALLBACKS_KEY in hass.data[DOMAIN]

    unload()

    assert ENTITY_CALLBACKS_KEY not in hass.data[DOMAIN]
    assert PENDING_ENTITIES_KEY not in hass.data[DOMAIN]


# ---------------------------------------------------------------------------
# Capteurs de reveil
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_wake_sensor_appears_after_config_set_without_reload(hass, fork_store):
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "sensor", add_entities)
    registry = _FakeRegistry()

    with patch("custom_components.roommind.fork.wake.er.async_get", return_value=registry):
        await wake_adapter.async_reconcile_entities(hass)
        add_entities.assert_not_called()

        await _configure_wake(fork_store, [PERSON_A])
        await wake_adapter.async_reconcile_entities(hass)

    entities = add_entities.call_args[0][0]
    assert [entity.entity_id for entity in entities] == ["sensor.roommind_wake_personne_a"]
    assert isinstance(entities[0], RoomMindWakeSensor)
    assert entities[0].unique_id == WAKE_UNIQUE_ID


@pytest.mark.asyncio
async def test_wake_sensor_is_removed_when_the_person_is_removed(hass, fork_store):
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "sensor", add_entities)
    registry = _FakeRegistry([_entry("sensor.renamed_by_user", WAKE_UNIQUE_ID)])

    with patch("custom_components.roommind.fork.wake.er.async_get", return_value=registry):
        await wake_adapter.async_reconcile_entities(hass)
        add_entities.assert_not_called()
        assert registry.removed == []

        await _configure_wake(fork_store, [])
        await wake_adapter.async_reconcile_entities(hass)

    assert registry.removed == ["sensor.renamed_by_user"]
    add_entities.assert_not_called()


@pytest.mark.asyncio
async def test_wake_reconcile_is_idempotent_for_two_fast_config_sets(hass, fork_store):
    """Deux config/set avant l'enregistrement HA ne creent pas de doublon."""
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "sensor", add_entities)
    registry = _FakeRegistry()

    with patch("custom_components.roommind.fork.wake.er.async_get", return_value=registry):
        await wake_adapter.async_reconcile_entities(hass)
        await wake_adapter.async_reconcile_entities(hass)

    add_entities.assert_called_once()
    assert len(add_entities.call_args[0][0]) == 1


@pytest.mark.asyncio
async def test_wake_renamed_entity_survives_and_is_removed_by_unique_id(hass, fork_store):
    """Sur un vrai registre, une entite renommee n'est ni dupliquee ni supprimee a tort."""
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "sensor", add_entities)
    registry = await _real_registry(hass)
    registry.async_get_or_create("sensor", DOMAIN, WAKE_UNIQUE_ID, suggested_object_id="renamed_by_user")

    with patch("custom_components.roommind.fork.wake.er.async_get", return_value=registry):
        await wake_adapter.async_reconcile_entities(hass)

        assert add_entities.call_count == 0
        assert registry.async_get_entity_id("sensor", DOMAIN, WAKE_UNIQUE_ID) == "sensor.renamed_by_user"

        await _clear_wake(fork_store)
        await wake_adapter.async_reconcile_entities(hass)

    assert registry.async_get_entity_id("sensor", DOMAIN, WAKE_UNIQUE_ID) is None


# ---------------------------------------------------------------------------
# Interrupteur invite
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_guest_switch_appears_as_soon_as_the_fork_is_configured(hass, fork_store):
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "switch", add_entities)
    registry = _FakeRegistry()

    with patch("custom_components.roommind.fork.guest.er.async_get", return_value=registry):
        await guest_adapter.async_reconcile_entities(hass)
        add_entities.assert_not_called()

        # Un reveil suffit : aucune chambre d'amis n'est necessaire.
        await _configure_wake(fork_store, [PERSON_A])
        await guest_adapter.async_reconcile_entities(hass)

    entities = add_entities.call_args[0][0]
    assert len(entities) == 1
    assert isinstance(entities[0], RoomMindGuestModeSwitch)
    assert entities[0].entity_id == GUEST_MODE_ENTITY_ID


@pytest.mark.asyncio
async def test_guest_switch_is_removed_when_the_fork_becomes_unconfigured(hass, fork_store):
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "switch", add_entities)
    registry = _FakeRegistry([_entry(GUEST_MODE_ENTITY_ID, GUEST_MODE_UNIQUE_ID, domain="switch")])

    with patch("custom_components.roommind.fork.guest.er.async_get", return_value=registry):
        await guest_adapter.async_reconcile_entities(hass)
        add_entities.assert_not_called()

        await _clear_wake(fork_store)
        await guest_adapter.async_reconcile_entities(hass)

    assert registry.removed == [GUEST_MODE_ENTITY_ID]


@pytest.mark.asyncio
async def test_guest_reconcile_is_idempotent_for_two_fast_config_sets(hass, fork_store):
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "switch", add_entities)
    registry = _FakeRegistry()

    with patch("custom_components.roommind.fork.guest.er.async_get", return_value=registry):
        await guest_adapter.async_reconcile_entities(hass)
        await guest_adapter.async_reconcile_entities(hass)

    add_entities.assert_called_once()


@pytest.mark.asyncio
async def test_guest_renamed_switch_survives_and_is_removed_by_unique_id(hass, fork_store):
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "switch", add_entities)
    registry = await _real_registry(hass)
    registry.async_get_or_create("switch", DOMAIN, GUEST_MODE_UNIQUE_ID, suggested_object_id="renamed_guest")

    with patch("custom_components.roommind.fork.guest.er.async_get", return_value=registry):
        await guest_adapter.async_reconcile_entities(hass)

        assert add_entities.call_count == 0
        assert registry.async_get_entity_id("switch", DOMAIN, GUEST_MODE_UNIQUE_ID) == "switch.renamed_guest"

        await _clear_wake(fork_store)
        await guest_adapter.async_reconcile_entities(hass)

    assert registry.async_get_entity_id("switch", DOMAIN, GUEST_MODE_UNIQUE_ID) is None


@pytest.mark.asyncio
async def test_guest_setup_adds_the_switch_for_a_wake_only_configuration(hass, mock_config_entry, fork_store):
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    hass.data[DOMAIN][mock_config_entry.entry_id] = MagicMock()
    add_entities = MagicMock()

    await guest_adapter.async_setup_entities(hass, mock_config_entry, add_entities)

    entities = add_entities.call_args[0][0]
    assert [entity.entity_id for entity in entities] == [GUEST_MODE_ENTITY_ID]


# ---------------------------------------------------------------------------
# Le signal de config/set declenche la reconciliation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_config_signal_reconciles_wake_entities(hass, mock_config_entry, fork_store):
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "sensor", add_entities)
    registry = _FakeRegistry()

    with (
        patch("custom_components.roommind.fork.wake.async_dispatcher_connect") as connect,
        patch("custom_components.roommind.fork.wake.er.async_get", return_value=registry),
    ):
        unload = await wake_adapter.async_start(hass, mock_config_entry)
        target = connect.call_args.args[2]

        await _configure_wake(fork_store, [PERSON_A])
        await target()

    assert callable(unload)
    assert [entity.entity_id for entity in add_entities.call_args[0][0]] == ["sensor.roommind_wake_personne_a"]


@pytest.mark.asyncio
async def test_config_signal_reconciles_the_guest_switch(hass, mock_config_entry, fork_store):
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "switch", add_entities)
    registry = _FakeRegistry()

    with (
        patch("custom_components.roommind.fork.guest.async_dispatcher_connect") as connect,
        patch("custom_components.roommind.fork.guest.er.async_get", return_value=registry),
    ):
        unload = await guest_adapter.async_start(hass, mock_config_entry)
        target = connect.call_args.args[2]

        await _configure_wake(fork_store, [PERSON_A])
        await target()

    assert callable(unload)
    assert [entity.entity_id for entity in add_entities.call_args[0][0]] == [GUEST_MODE_ENTITY_ID]
