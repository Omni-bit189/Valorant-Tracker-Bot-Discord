from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)

DEFAULT_HIGH_THRESHOLD = 400
DEFAULT_LOW_THRESHOLD = 200

DEFAULT_HIGH_COMMENTS = (
    "Certified lobby terror. Someone check their PC for smoke.",
    "That was not a game. That was a highlight reel.",
    "Put this performance in a museum.",
    "The enemy team has filed a missing person report.",
    "Somebody call the fire department. They were cooking.",
    "The scoreboard is glowing. So is their rank.",
    "Aim so sharp it should come with a warning label.",
    "They queued for VALORANT and left with a victory lap.",
)

DEFAULT_LOW_COMMENTS = (
    "That was a rough one. We will not tell anyone.",
    "This one goes in the 'we do not talk about it' folder.",
    "They queued for VALORANT. The enemy queued for target practice.",
    "Statistically, someone has to have a bad game. Today, it was them.",
    "At least the respawn timer worked.",
    "They were doing a pacifist run. Very committed.",
    "The carry is in another lobby.",
    "Even the Spike is asking for a new teammate.",
)


@dataclass(frozen=True)
class CommentPool:
    high: tuple[str, ...] = ()
    low: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommentBook:
    high: tuple[str, ...] = ()
    low: tuple[str, ...] = ()
    members: dict[int, CommentPool] = field(default_factory=dict)
    players: dict[str, CommentPool] = field(default_factory=dict)
    high_threshold: int = DEFAULT_HIGH_THRESHOLD
    low_threshold: int = DEFAULT_LOW_THRESHOLD

    def pick(
        self,
        score: int | float | None,
        *,
        riot_key: str,
        discord_user_id: int | None = None,
        rng: random.Random | None = None,
    ) -> str | None:
        """Pick a funny comment for an extreme score, or return None."""
        if score is None:
            return None
        if score > self.high_threshold:
            tier = "high"
        elif score < self.low_threshold:
            tier = "low"
        else:
            return None

        pools: list[CommentPool | None] = []
        if discord_user_id:
            pools.append(self.members.get(int(discord_user_id)))
        pools.append(self.players.get(riot_key.casefold()))
        for pool in pools:
            if pool is None:
                continue
            options = pool.high if tier == "high" else pool.low
            if options:
                return (rng or random).choice(options)

        options = self.high if tier == "high" else self.low
        if not options:
            return None
        return (rng or random).choice(options)


def default_comment_book() -> CommentBook:
    return CommentBook(
        high=DEFAULT_HIGH_COMMENTS,
        low=DEFAULT_LOW_COMMENTS,
    )


def _parse_threshold(raw: str, default: int) -> int:
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(0, min(500, value))


def parse_comments(text: str) -> CommentBook:
    """Parse the editable comments file.

    Sections: [settings], [high], [low], [member:<discord_id>:<high|low>]
    and [player:<Name#TAG>:<high|low>].
    """
    high: list[str] = []
    low: list[str] = []
    members: dict[int, dict[str, list[str]]] = {}
    players: dict[str, dict[str, list[str]]] = {}
    high_threshold = DEFAULT_HIGH_THRESHOLD
    low_threshold = DEFAULT_LOW_THRESHOLD

    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue

        if section == "settings":
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().lower()
            if key == "high_threshold":
                high_threshold = _parse_threshold(value, high_threshold)
            elif key == "low_threshold":
                low_threshold = _parse_threshold(value, low_threshold)
            continue

        if section == "high":
            high.append(line)
            continue
        if section == "low":
            low.append(line)
            continue

        kind, _, rest = section.partition(":")
        if kind not in ("member", "player") or ":" not in rest:
            continue
        target, _, tier = rest.rpartition(":")
        tier = tier.strip().lower()
        target = target.strip()
        if tier not in ("high", "low") or not target:
            continue

        if kind == "member":
            if not target.isdigit():
                logger.warning("Ignoring bad member section [%s].", section)
                continue
            pool = members.setdefault(int(target), {"high": [], "low": []})
            pool[tier].append(line)
        else:
            key = target.casefold()
            pool = players.setdefault(key, {"high": [], "low": []})
            pool[tier].append(line)

    return CommentBook(
        high=tuple(high),
        low=tuple(low),
        members={
            member_id: CommentPool(
                high=tuple(pool["high"]), low=tuple(pool["low"])
            )
            for member_id, pool in members.items()
        },
        players={
            key: CommentPool(high=tuple(pool["high"]), low=tuple(pool["low"]))
            for key, pool in players.items()
        },
        high_threshold=high_threshold,
        low_threshold=low_threshold,
    )


def load_comments(path: str | Path) -> CommentBook:
    """Load the comments file. Falls back to built-in comments if missing."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        logger.warning(
            "Could not read comments file %s. Using built-in comments.", path
        )
        return default_comment_book()
    return parse_comments(text)


def apply_guild_comments(
    book: CommentBook,
    *,
    high_threshold: int | None = None,
    low_threshold: int | None = None,
    player_comments: Iterable[Any] = (),
) -> CommentBook:
    """Overlay server-specific thresholds and player comments from Discord."""
    grouped: dict[str, dict[str, list[str]]] = {}
    for item in player_comments:
        if isinstance(item, dict):
            riot_key = item.get("riot_key")
            tier = item.get("tier")
            comment = item.get("comment")
        else:
            riot_key = getattr(item, "riot_key", None)
            tier = getattr(item, "tier", None)
            comment = getattr(item, "comment", None)
        if not isinstance(riot_key, str) or not riot_key:
            continue
        if not isinstance(tier, str) or not isinstance(comment, str):
            continue
        tier = tier.strip().lower()
        comment = comment.strip()
        if tier not in ("high", "low") or not comment:
            continue
        pool = grouped.setdefault(
            riot_key.strip().casefold(), {"high": [], "low": []}
        )
        pool[tier].append(comment)

    players = dict(book.players)
    for key, pool in grouped.items():
        existing = players.get(key)
        players[key] = CommentPool(
            high=tuple(pool["high"])
            + (existing.high if existing is not None else ()),
            low=tuple(pool["low"])
            + (existing.low if existing is not None else ()),
        )
    return CommentBook(
        high=book.high,
        low=book.low,
        members=dict(book.members),
        players=players,
        high_threshold=book.high_threshold
        if high_threshold is None
        else max(0, min(500, int(high_threshold))),
        low_threshold=book.low_threshold
        if low_threshold is None
        else max(0, min(500, int(low_threshold))),
    )
