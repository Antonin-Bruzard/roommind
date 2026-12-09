"""Adaptateur mode invite du fork RoomMind.

Ce module accueillera les copies en memoire de piece et de reglages et le
switch de mode invite. Il ne fait rien tant que rien n'est configure (A8). Les
stubs gardent des signatures stables pour ne pas faire confluer les taches
paralleles sur les memes fichiers.

La fonction H2 ne doit jamais muter les objets recus en place : la facade leur
passe une copie, et ces objets sont partages avec le reste du cycle amont.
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
    """Demarre le sous-systeme invite (H1). No-op tant que non configure."""

    def _unload() -> None:
        return None

    return _unload


async def async_adjust_room(
    hass: HomeAssistant,
    room: dict,
    settings: dict,
    *,
    now: datetime | None = None,
) -> tuple[dict, dict]:
    """Ajuste des copies en memoire de la piece et des reglages (H2)."""
    return room, settings


async def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Ajoute les entites du mode invite (H5). No-op tant que non configure."""
    return None
