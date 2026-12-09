"""Entites du fork ajoutees ou retirees sans rechargement (H5, config/set)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.roommind.const import DOMAIN
from custom_components.roommind.fork import async_setup_entities as facade_setup_entities
from custom_components.roommind.fork import guest as guest_adapter
from custom_components.roommind.fork import wake as wake_adapter
from custom_components.roommind.fork.guest import GUEST_MODE_ENTITY_ID, RoomMindGuestModeSwitch
from custom_components.roommind.fork.store import FORK_DATA_KEY, SECTION_WAKE
from custom_components.roommind.fork.wake import RoomMindWakeSensor

AREA = "piece_exemple"
PERSON_A = "person.personne_a"
SOURCE_A = "sensor.personne_a_next_alarm"
WAKE_ENTITY_ID = "sensor.roommind_wake_personne_a"
WAKE_UNIQUE_ID = "roommindfork_wake_personne_a"


class _FakeRegistry:
    """Registre d'entites minimal, suffisant pour l'ajout/retrait dynamique."""

    def __init__(self, entries: list[SimpleNamespace] | None = None) -> None:
        self.entities = {entry.entity_id: entry for entry in entries or []}
        self.removed: list[str] = []

    def async_get(self, entity_id: str) -> SimpleNamespace | None:
        return self.entities.get(entity_id)

    def async_remove(self, entity_id: str) -> None:
        self.removed.append(entity_id)
        self.entities.pop(entity_id, None)


def _entry(entity_id: str, unique_id: str) -> SimpleNamespace:
    return SimpleNamespace(entity_id=entity_id, unique_id=unique_id)


def _attach(hass, store) -> None:
    hass.data.setdefault(DOMAIN, {})[FORK_DATA_KEY] = store


def _save_callback(hass, platform: str, add_entities: MagicMock) -> None:
    hass.data.setdefault(DOMAIN, {}).setdefault("fork_entity_callbacks", {})[platform] = add_entities


async def _configure_wake(store, persons: list[str]) -> None:
    await store.async_set_section(
        SECTION_WAKE,
        {"rooms": {AREA: {"persons": [{"person_entity": person, "sources": [SOURCE_A]} for person in persons]}}},
    )


# ---------------------------------------------------------------------------
# H5 garde le callback meme avant configuration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["sensor", "switch"])
async def test_h5_keeps_the_platform_callback_before_configuration(hass, mock_config_entry, platform):
    add_entities = MagicMock()
    await facade_setup_entities(hass, mock_config_entry, add_entities, platform)

    assert hass.data[DOMAIN]["fork_entity_callbacks"][platform] is add_entities
    add_entities.assert_not_called()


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
    assert [entity.entity_id for entity in entities] == [WAKE_ENTITY_ID]
    assert isinstance(entities[0], RoomMindWakeSensor)
    assert entities[0].unique_id == WAKE_UNIQUE_ID


@pytest.mark.asyncio
async def test_wake_sensor_is_removed_when_the_person_is_removed(hass, fork_store):
    await _configure_wake(fork_store, [PERSON_A])
    _attach(hass, fork_store)
    add_entities = MagicMock()
    _save_callback(hass, "sensor", add_entities)
    registry = _FakeRegistry([_entry(WAKE_ENTITY_ID, WAKE_UNIQUE_ID)])

    with patch("custom_components.roommind.fork.wake.er.async_get", return_value=registry):
        await wake_adapter.async_reconcile_entities(hass)
        add_entities.assert_not_called()
        assert registry.removed == []

        await _configure_wake(fork_store, [])
        await wake_adapter.async_reconcile_entities(hass)

    assert registry.removed == [WAKE_ENTITY_ID]
    add_entities.assert_not_called()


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
    registry = _FakeRegistry([_entry(GUEST_MODE_ENTITY_ID, "roommindfork_guest_mode")])

    with patch("custom_components.roommind.fork.guest.er.async_get", return_value=registry):
        await guest_adapter.async_reconcile_entities(hass)
        add_entities.assert_not_called()

        await fork_store.async_set_section(SECTION_WAKE, {"rooms": {}})
        await guest_adapter.async_reconcile_entities(hass)

    assert registry.removed == [GUEST_MODE_ENTITY_ID]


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
    assert [entity.entity_id for entity in add_entities.call_args[0][0]] == [WAKE_ENTITY_ID]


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
