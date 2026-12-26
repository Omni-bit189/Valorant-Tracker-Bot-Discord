from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class GameMode:
    key: str
    label: str
    aliases: tuple[str, ...]


GAME_MODES: tuple[GameMode, ...] = (
    GameMode("competitive", "Competitive", ("competitive",)),
    GameMode("unrated", "Unrated", ("unrated",)),
    GameMode("swiftplay", "Swiftplay", ("swiftplay",)),
    GameMode("premier", "Premier", ("premier",)),
    GameMode("deathmatch", "Deathmatch", ("deathmatch",)),
    GameMode(
        "teamdeathmatch",
        "Team Deathmatch",
        ("team deathmatch", "teamdeathmatch", "hurm"),
    ),
    GameMode("spikerush", "Spike Rush", ("spike rush", "spikerush")),
    GameMode("escalation", "Escalation", ("escalation",)),
    GameMode("replication", "Replication", ("replication",)),
    GameMode(
        "snowballfight",
        "Snowball Fight",
        ("snowball fight", "snowballfight", "snowball"),
    ),
    GameMode("skirmish", "Skirmish", ("skirmish",)),
    GameMode("knockout", "Knockout", ("knockout", "dodgeball")),
    GameMode("custom", "Custom Game", ("custom", "custom game")),
)

VALID_MODE_KEYS = tuple(mode.key for mode in GAME_MODES)
MODE_LABELS = {mode.key: mode.label for mode in GAME_MODES}
_ALIAS_TO_KEY = {
    alias: mode.key for mode in GAME_MODES for alias in mode.aliases
}


def match_mode_keys(summary: Any) -> set[str]:
    """Return the known game-mode keys for a match summary."""
    values = (
        getattr(summary, "queue_name", ""),
        getattr(summary, "queue_id", ""),
        getattr(summary, "mode_type", ""),
    )
    keys: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        key = _ALIAS_TO_KEY.get(value.strip().lower())
        if key:
            keys.add(key)
    return keys


def is_mode_allowed(summary: Any, allowed_modes: list[str] | None) -> bool:
    """Return True if the match mode passes the server's mode filter.

    An empty or missing filter allows every mode.
    """
    if not allowed_modes:
        return True
    wanted = {mode.strip().lower() for mode in allowed_modes if mode}
    return bool(match_mode_keys(summary) & wanted)
