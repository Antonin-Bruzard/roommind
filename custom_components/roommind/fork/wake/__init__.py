"""Adaptateur reveil du fork RoomMind.

Ce module accueillera la lecture des capteurs de reveil et l'ajustement des
blocs de planning. Il ne fait rien tant que rien n'est configure (A8). Les
stubs gardent des signatures stables pour ne pas faire confluer les taches
paralleles sur les memes fichiers.

Les fonctions H3/H4 ne doivent jamais muter les objets recus en place : la
facade leur passe une copie, et le cache de blocs amont reste la reference
lue par les diagnostics (S20).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback


async def async_start(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Demarre le sous-systeme reveil (H1). No-op tant que non configure."""

    def _unload() -> None:
        return None

    return _unload


async def async_adjust_schedule_blocks(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    *,
    now: datetime | None = None,
) -> dict | None:
    """Ajuste les blocs de planning (H3). No-op tant que non configure."""
    return schedule_blocks


def resolve_schedule_block_state(
    hass: HomeAssistant,
    room: dict,
    schedule_blocks: dict | None,
    state_unavailable: bool,
    state_on: bool,
    *,
    now: datetime | None = None,
) -> tuple[bool, bool]:
    """Deduit l'on/off des blocs ajustes (H4). No-op tant que non configure."""
    return state_unavailable, state_on


async def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Ajoute les entites de reveil (H5). No-op tant que non configure."""
    return None
