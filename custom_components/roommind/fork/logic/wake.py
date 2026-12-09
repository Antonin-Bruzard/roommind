"""Logique pure du reveil (A9, A10).

Aucun import Home Assistant : les etats de capteurs sont passes en argument et
les horodatages deja convertis dans le fuseau local. Les fonctions separent
deux etapes :

- choisir le reveil retenu du jour (par personne, puis par piece) ;
- deplacer le premier creneau confort du matin sur ce reveil.

Une valeur absente, illisible, sans fuseau ou hors de la fenetre est ignoree :
le planning amont reste inchange (A9, S14).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, time
from typing import Any

#: Ordre des jours utilise par les plannings Home Assistant (lundi = 0).
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

#: Taille maximale de la liste ``next_alarms`` lue (S2).
MAX_NEXT_ALARMS = 24

#: Cles acceptees dans un element de ``next_alarms`` (capteur Garmin Connect).
_ALARM_TIME_KEYS = ("timestamp", "datetime", "time", "alarm", "date_time")


def parse_wake_timestamp(value: Any) -> datetime | None:
    """Horodatage de reveil avec fuseau, sinon ``None``.

    Accepte un ``datetime`` deja construit ou une chaine ISO. Un horodatage
    sans fuseau est refuse : il ne permet pas de situer le reveil dans le jour
    local (S2).
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _alarm_item_timestamp(item: Any) -> datetime | None:
    if isinstance(item, str):
        return parse_wake_timestamp(item)
    if isinstance(item, Mapping):
        for key in _ALARM_TIME_KEYS:
            if key in item:
                parsed = parse_wake_timestamp(item[key])
                if parsed is not None:
                    return parsed
    return None


def source_wake_candidates(state: Any, attributes: Mapping[str, Any] | None) -> list[datetime]:
    """Reveils candidats d'une source : etat horodatage et attribut ``next_alarms``.

    L'etat ``unknown``/``unavailable`` ou illisible est ignore. La liste
    ``next_alarms`` est tronquee a :data:`MAX_NEXT_ALARMS` ; ses elements
    invalides sont ignores un par un.
    """
    candidates: list[datetime] = []
    state_value = getattr(state, "state", state)
    if isinstance(state_value, str) and state_value.strip().lower() not in ("unknown", "unavailable", ""):
        parsed = parse_wake_timestamp(state_value)
        if parsed is not None:
            candidates.append(parsed)

    alarms = None if attributes is None else attributes.get("next_alarms")
    if isinstance(alarms, list):
        for item in alarms[:MAX_NEXT_ALARMS]:
            parsed = _alarm_item_timestamp(item)
            if parsed is not None:
                candidates.append(parsed)
    return candidates


def minutes_of_day(value: time | str) -> int | None:
    """Minutes depuis minuit pour une heure ``HH:MM[:SS]`` ou un ``time``."""
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    if not isinstance(value, str):
        return None
    parts = value.split(":")
    if len(parts) < 2:
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return None
    return hour * 60 + minute


def _local_date(value: datetime) -> date:
    return value.date()


def select_person_wake(
    candidates: Iterable[datetime],
    *,
    retained: datetime | None,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
) -> datetime | None:
    """Reveil du jour d'une personne.

    Tant que le reveil retenu est encore futur, les sources font foi a chaque
    cycle : une source plus tardive, une alarme modifiee ou une source qui
    apparait remplacent le retenu avant la sonnerie (A9). Une fois l'heure
    passee (``retained <= now``), ou sans aucun candidat valide, le retenu est
    conserve : c'est ce qui le fait survivre au passage de la source a l'alarme
    suivante et au redemarrage (A10). Les candidats d'un autre jour (alarme de
    demain) sont ignores.
    """
    if retained is not None and retained <= now:
        return retained
    best: datetime | None = None
    for candidate in candidates:
        if candidate.tzinfo is None:
            continue
        if _local_date(candidate) != _local_date(now):
            continue
        minutes = candidate.hour * 60 + candidate.minute
        if not window_start_minutes <= minutes < window_end_minutes:
            continue
        if candidate <= now:
            continue
        if best is None or candidate < best:
            best = candidate
    if best is not None:
        return best
    return retained


def select_room_wake(person_wakes: Iterable[datetime | None]) -> datetime | None:
    """Reveil de la piece : le plus tot des reveils retenus des personnes."""
    best: datetime | None = None
    for wake in person_wakes:
        if wake is not None and (best is None or wake < best):
            best = wake
    return best


def _block_seconds(value: Any) -> int | None:
    """Secondes depuis minuit pour un bord de bloc (``time`` ou texte)."""
    if isinstance(value, time):
        return value.hour * 3600 + value.minute * 60 + value.second
    if not isinstance(value, str):
        return None
    parts = value.split(":")
    if len(parts) < 2:
        return None
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None
    hour, minute = numbers[0], numbers[1]
    second = numbers[2] if len(numbers) > 2 else 0
    if not 0 <= hour <= 23 or not 0 <= minute <= 59 or not 0 <= second <= 59:
        return None
    return hour * 3600 + minute * 60 + second


def find_morning_block(
    day_blocks: Any,
    *,
    window_start_minutes: int,
    window_end_minutes: int,
) -> int | None:
    """Index du premier bloc du jour qui commence dans la fenetre du matin.

    Un bloc qui a commence avant la fenetre ne compte pas (A9 : « le premier
    bloc du jour qui commence dans la fenetre »).
    """
    if not isinstance(day_blocks, list):
        return None
    for index, block in enumerate(day_blocks):
        if not isinstance(block, Mapping):
            continue
        start = _block_seconds(block.get("from"))
        if start is None:
            continue
        minutes = start // 60
        if window_start_minutes <= minutes < window_end_minutes:
            return index
    return None


def _format_seconds(seconds: int) -> str:
    seconds = max(0, min(seconds, 24 * 3600 - 1))
    hour, remainder = divmod(seconds, 3600)
    minute, second = divmod(remainder, 60)
    return f"{hour:02d}:{minute:02d}:{second:02d}"


def adjust_morning_block(
    day_blocks: list[Any],
    index: int,
    wake: datetime,
    *,
    min_comfort_minutes: int,
) -> list[Any]:
    """Copie des blocs du jour avec le creneau du matin demarre au reveil.

    Le creneau finit au plus tard de sa fin prevue et de ``reveil + duree
    minimale`` (A9). Il demarre toujours au reveil, meme s'il tombe apres la
    fin initiale : le confort dure alors au moins la duree minimale.
    """
    adjusted = list(day_blocks)
    block = dict(adjusted[index])
    wake_seconds = wake.hour * 3600 + wake.minute * 60 + wake.second
    original_end = _block_seconds(block.get("to"))
    minimum_end = wake_seconds + min_comfort_minutes * 60
    end_seconds = minimum_end if original_end is None else max(original_end, minimum_end)
    block["from"] = _format_seconds(wake_seconds)
    block["to"] = _format_seconds(end_seconds)
    adjusted[index] = block
    return adjusted


def apply_wake_to_schedule(
    schedule_blocks: Any,
    wake: datetime,
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
    min_comfort_minutes: int,
) -> Any:
    """Planning hebdomadaire avec le creneau du matin ajuste, ou l'entree telle quelle.

    Fonction de commodite : localise le jour courant de ``now``, trouve le
    premier creneau du matin et le decale. Sans bloc eligible, l'objet recu est
    renvoye inchange (le cache amont n'est jamais mute).
    """
    if not isinstance(schedule_blocks, Mapping):
        return schedule_blocks
    day = WEEKDAYS[now.weekday()]
    day_blocks = schedule_blocks.get(day)
    index = find_morning_block(
        day_blocks,
        window_start_minutes=window_start_minutes,
        window_end_minutes=window_end_minutes,
    )
    if index is None or not isinstance(day_blocks, list):
        return schedule_blocks
    adjusted_day = adjust_morning_block(day_blocks, index, wake, min_comfort_minutes=min_comfort_minutes)
    if index > 0:
        previous = adjusted_day[index - 1]
        if isinstance(previous, Mapping):
            wake_seconds = wake.hour * 3600 + wake.minute * 60 + wake.second
            previous_start = _block_seconds(previous.get("from"))
            previous_end = _block_seconds(previous.get("to"))
            if (
                previous_start is not None
                and previous_start < wake_seconds
                and previous_end is not None
                and previous_end > wake_seconds
            ):
                truncated = dict(previous)
                truncated["to"] = _format_seconds(wake_seconds)
                adjusted_day[index - 1] = truncated
    result = dict(schedule_blocks)
    result[day] = adjusted_day
    return result


def wake_matches_blocks(
    schedule_blocks: Any,
    wake: datetime,
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
) -> bool:
    """Vrai si le creneau du matin commence bien a ``wake`` dans ces blocs.

    Sert a l'accroche H4 : on ne deduit l'on/off des blocs ajustes que si le
    reveil y a effectivement ete applique.
    """
    if not isinstance(schedule_blocks, Mapping):
        return False
    day_blocks = schedule_blocks.get(WEEKDAYS[now.weekday()])
    index = find_morning_block(
        day_blocks,
        window_start_minutes=window_start_minutes,
        window_end_minutes=window_end_minutes,
    )
    if index is None or not isinstance(day_blocks, list):
        return False
    block = day_blocks[index]
    if not isinstance(block, Mapping):
        return False
    start = _block_seconds(block.get("from"))
    return start == wake.hour * 3600 + wake.minute * 60 + wake.second


def wake_window_minutes(config: Mapping[str, Any]) -> tuple[int, int]:
    """Fenetre du matin d'une piece, en minutes depuis minuit.

    Une fenetre illisible retombe sur 04:00-11:00 (defauts de la grille) : une
    erreur de configuration ne doit pas elargir le planning (S14).
    """
    start = minutes_of_day(config.get("window_start", "04:00:00"))
    end = minutes_of_day(config.get("window_end", "11:00:00"))
    if start is None or end is None or start >= end:
        return 4 * 60, 11 * 60
    return start, end
