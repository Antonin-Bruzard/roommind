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
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

#: Ordre des jours utilise par les plannings Home Assistant (lundi = 0).
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

#: Taille maximale de la liste ``next_alarms`` lue (S2).
MAX_NEXT_ALARMS = 24

#: Cles acceptees dans un element de ``next_alarms`` (capteur Garmin Connect).
_ALARM_TIME_KEYS = ("timestamp", "datetime", "time", "alarm", "date_time")

#: Actions possibles pour le creneau du matin d'une piece.
ACTION_NONE = "none"
ACTION_WAKE = "wake"
ACTION_REMOVE = "remove"


@dataclass(frozen=True)
class WakeDecision:
    """Decision du fork pour le creneau du matin, partagee par H3 et H4.

    ``action`` vaut ``ACTION_WAKE`` (demarrer au reveil ``wake``),
    ``ACTION_REMOVE`` (retirer le creneau du matin, retour en eco) ou
    ``ACTION_NONE`` (planning inchange). Le calcul de la decision est le meme
    pour les deux accroches : seule l'ecriture dans les blocs difere.
    """

    action: str
    wake: datetime | None = None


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


def _retained_in_window(
    wake: datetime,
    now: datetime,
    *,
    window_start_minutes: int,
    window_end_minutes: int,
) -> bool:
    """Vrai si un reveil retenu tombe aujourd'hui dans la fenetre du matin."""
    if wake.tzinfo is None or _local_date(wake) != _local_date(now):
        return False
    minutes = wake.hour * 60 + wake.minute
    return window_start_minutes <= minutes < window_end_minutes


def decide_room_wake(
    present_wake: datetime | None,
    absent_retained_wakes: Iterable[datetime],
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
) -> WakeDecision:
    """Decision du matin pour une piece (A9, ADR-021).

    Un reveil des presents garde le comportement historique : le creneau
    demarre au reveil le plus tot. Sans reveil des presents, un reveil retenu
    d'une personne absente, aujourd'hui et dans la fenetre, retire le creneau
    du matin (retour en eco). Sinon le planning reste inchange.
    """
    if present_wake is not None:
        return WakeDecision(ACTION_WAKE, present_wake)
    for wake in absent_retained_wakes:
        if _retained_in_window(
            wake,
            now,
            window_start_minutes=window_start_minutes,
            window_end_minutes=window_end_minutes,
        ):
            return WakeDecision(ACTION_REMOVE)
    return WakeDecision(ACTION_NONE)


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


def remove_morning_block(
    schedule_blocks: Any,
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
) -> Any:
    """Planning hebdomadaire sans le creneau du matin du jour, ou l'entree telle quelle.

    Retire le premier bloc du jour qui commence dans la fenetre ; les autres
    blocs du jour et les autres jours restent identiques. Une copie est
    renvoyee : le cache amont n'est jamais mute (S20). Sans bloc eligible,
    l'objet recu est renvoye inchange.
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
    result = dict(schedule_blocks)
    result[day] = [block for position, block in enumerate(day_blocks) if position != index]
    return result


def apply_decision_to_schedule(
    decision: WakeDecision,
    schedule_blocks: Any,
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
    min_comfort_minutes: int,
) -> Any:
    """Applique la decision du matin aux blocs, ou renvoie l'entree telle quelle.

    H3 et H4 partagent la meme decision : H3 utilise cette fonction pour ecrire
    les blocs, H4 la verification ``decision_matches_blocks`` ci-dessous.
    """
    if decision.action == ACTION_WAKE and decision.wake is not None:
        return apply_wake_to_schedule(
            schedule_blocks,
            decision.wake,
            now=now,
            window_start_minutes=window_start_minutes,
            window_end_minutes=window_end_minutes,
            min_comfort_minutes=min_comfort_minutes,
        )
    if decision.action == ACTION_REMOVE:
        return remove_morning_block(
            schedule_blocks,
            now=now,
            window_start_minutes=window_start_minutes,
            window_end_minutes=window_end_minutes,
        )
    return schedule_blocks


def _active_block_index(day_blocks: list[Any], now_seconds: int) -> int | None:
    for index, block in enumerate(day_blocks):
        if not isinstance(block, Mapping):
            continue
        start = _block_seconds(block.get("from"))
        end = _block_seconds(block.get("to"))
        if start is not None and end is not None and start <= now_seconds < end:
            return index
    return None


def morning_block_removed(
    schedule_blocks: Any,
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
) -> bool:
    """Vrai si le creneau du matin a ete retire des blocs recus.

    Analyse les blocs ajustes sans les blocs d'origine (H4 recoit la sortie de
    H3). Le retrait est constate quand le premier bloc de la fenetre est encore
    dans le futur, ou qu'aucun bloc de la fenetre ne reste : le creneau du
    matin, qui commencait auparavant, n'est plus la. Un bloc de la fenetre
    deja commence (actif ou passe) signifie que le creneau du matin est encore
    present ; H4 ne doit alors pas forcer l'arret.
    """
    if not isinstance(schedule_blocks, Mapping):
        return False
    day_blocks = schedule_blocks.get(WEEKDAYS[now.weekday()])
    if not isinstance(day_blocks, list):
        return False
    now_seconds = now.hour * 3600 + now.minute * 60 + now.second
    index = find_morning_block(
        day_blocks,
        window_start_minutes=window_start_minutes,
        window_end_minutes=window_end_minutes,
    )
    if index is None:
        return _active_block_index(day_blocks, now_seconds) is None
    # ``find_morning_block`` ne renvoie que des blocs ``Mapping`` dont ``from``
    # est lisible : aucune garde defensive n'est atteignable ici.
    block = day_blocks[index]
    start = _block_seconds(block.get("from"))
    return start is not None and start > now_seconds


def decision_matches_blocks(
    decision: WakeDecision,
    schedule_blocks: Any,
    *,
    now: datetime,
    window_start_minutes: int,
    window_end_minutes: int,
) -> bool:
    """Vrai si les blocs recus refletent bien la decision du matin (H4).

    Symetrique de ``wake_matches_blocks`` pour un reveil : un reveil doit avoir
    demarre le creneau du matin, un retrait doit l'avoir fait disparaitre.
    """
    if decision.action == ACTION_WAKE and decision.wake is not None:
        return wake_matches_blocks(
            schedule_blocks,
            decision.wake,
            now=now,
            window_start_minutes=window_start_minutes,
            window_end_minutes=window_end_minutes,
        )
    if decision.action == ACTION_REMOVE:
        return morning_block_removed(
            schedule_blocks,
            now=now,
            window_start_minutes=window_start_minutes,
            window_end_minutes=window_end_minutes,
        )
    return False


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
