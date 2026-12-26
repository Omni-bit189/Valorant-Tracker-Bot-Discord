from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence
from urllib.parse import quote

TRACKER_MATCH_URL = "https://tracker.gg/valorant/match/{match_id}"
TRACKER_PROFILE_URL = "https://tracker.gg/valorant/profile/riot/{riot_id}/overview"


class RiotIdError(ValueError):
    """Raised when a Riot ID is not in Name#Tag form."""


@dataclass(frozen=True)
class RiotId:
    name: str
    tag: str

    @property
    def display(self) -> str:
        return f"{self.name}#{self.tag}"

    @property
    def key(self) -> str:
        return self.display.casefold()

    @property
    def tracker_url(self) -> str:
        return TRACKER_PROFILE_URL.format(riot_id=quote(self.display, safe=""))


def parse_riot_id(value: str) -> RiotId:
    raw = (value or "").strip()
    if "#" not in raw:
        raise RiotIdError("Use a Riot ID with a tag, for example Player#EU1.")
    name, tag = raw.rsplit("#", 1)
    name = name.strip()
    tag = tag.strip()
    if not name:
        raise RiotIdError("The Riot ID needs a player name before #.")
    if "#" in name:
        raise RiotIdError("Use one # between the player name and the tag.")
    if not tag or any(char.isspace() for char in tag):
        raise RiotIdError("The Riot ID needs a tag after #, with no spaces.")
    if len(name) > 40 or len(tag) > 10:
        raise RiotIdError("That Riot ID is too long.")
    return RiotId(name=name, tag=tag)


@dataclass(frozen=True)
class PlayerMatchStats:
    riot_id: str
    riot_key: str
    puuid: str
    name: str
    tag: str
    agent: str
    team_id: str
    result: str
    team_score: int | None
    enemy_score: int | None
    kills: int
    deaths: int
    assists: int
    total_score: int
    rounds: int
    acs: int | None
    adr: int | None
    headshots: int
    bodyshots: int
    legshots: int
    headshot_pct: float | None
    damage_dealt: int
    damage_received: int
    tier: str | None
    performance_score: int | None = None

    @property
    def profile_url(self) -> str:
        return TRACKER_PROFILE_URL.format(riot_id=quote(self.riot_id, safe=""))

    @property
    def kd(self) -> float:
        return self.kills / self.deaths if self.deaths else float(self.kills)


@dataclass(frozen=True)
class MatchSummary:
    match_id: str
    map_name: str
    queue_name: str
    started_at: str
    started_at_ts: int
    region: str | None
    is_completed: bool
    rounds: int
    players: tuple[PlayerMatchStats, ...]
    queue_id: str = ""
    mode_type: str = ""

    @property
    def tracker_url(self) -> str:
        return TRACKER_MATCH_URL.format(match_id=quote(self.match_id, safe=""))

    def tracked_stats(self, riot_keys: Iterable[str]) -> list[PlayerMatchStats]:
        wanted = set(riot_keys)
        return [player for player in self.players if player.riot_key in wanted]


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_str(value: Any, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_opt_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_opt_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _performance_from_raw(raw_player: dict[str, Any]) -> int | None:
    performance = _as_dict(raw_player.get("performance"))
    score = _as_opt_float(performance.get("score"))
    if score is None:
        return None
    return max(0, min(500, int(round(score))))


def _raw_performance_value(player: PlayerMatchStats) -> float:
    headshot_pct = player.headshot_pct or 0.0
    if player.rounds > 0:
        adr = player.damage_dealt / player.rounds
        kpr = player.kills / player.rounds
        dpr = player.deaths / player.rounds
        apr = player.assists / player.rounds
        return (
            adr * 0.6
            + kpr * 180.0
            - dpr * 70.0
            + apr * 60.0
            + headshot_pct * 0.5
        )
    return (
        player.damage_dealt / 100.0
        + player.kills * 3.0
        + player.assists * 1.5
        - player.deaths * 1.5
        + headshot_pct * 0.2
    )


def estimate_performance_scores(players: Sequence[PlayerMatchStats]) -> list[int]:
    """Estimate a 0-500 performance score from combat stats.

    This is a fallback for when the API has no Riot Performance Score. It
    compares each player to the other players in the same match.
    """
    raws = [_raw_performance_value(player) for player in players]
    if len(raws) < 2:
        return [250 for _ in raws]
    mean = sum(raws) / len(raws)
    variance = sum((value - mean) ** 2 for value in raws) / len(raws)
    std = math.sqrt(variance)
    if std < 1e-9:
        return [250 for _ in raws]
    return [
        max(0, min(500, int(round(250 + 65.0 * (value - mean) / std))))
        for value in raws
    ]


def _parse_started_at(value: str) -> tuple[str, int]:
    if not value:
        return "", 0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value, 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return value, int(parsed.timestamp())


def parse_match(raw: dict[str, Any]) -> MatchSummary | None:
    """Convert one HenrikDev v4 match object into the bot's match model."""
    if not isinstance(raw, dict):
        return None

    metadata = _as_dict(raw.get("metadata"))
    match_id = _as_str(metadata.get("match_id"))
    if not match_id:
        return None

    map_name = _as_str(_as_dict(metadata.get("map")).get("name"), "Unknown map")
    queue_data = _as_dict(metadata.get("queue"))
    queue_id = _as_str(queue_data.get("id"))
    mode_type = _as_str(queue_data.get("mode_type"))
    queue_name = (
        _as_str(queue_data.get("name"))
        or queue_id
        or "Unknown mode"
    )
    started_at, started_at_ts = _parse_started_at(_as_str(metadata.get("started_at")))
    region = _as_str(metadata.get("region")) or None
    is_completed = bool(metadata.get("is_completed", False))

    teams: dict[str, dict[str, Any]] = {}
    raw_teams = raw.get("teams")
    if isinstance(raw_teams, list):
        for raw_team in raw_teams:
            if not isinstance(raw_team, dict):
                continue
            team_id = _as_str(raw_team.get("team_id"))
            if not team_id:
                continue
            round_data = _as_dict(raw_team.get("rounds"))
            won_rounds = _as_opt_int(round_data.get("won"))
            lost_rounds = _as_opt_int(round_data.get("lost"))
            team_won = raw_team.get("won") if isinstance(raw_team.get("won"), bool) else None
            teams[team_id] = {
                "won_rounds": won_rounds,
                "lost_rounds": lost_rounds,
                "won": team_won,
            }

    raw_rounds = raw.get("rounds")
    round_count = len(raw_rounds) if isinstance(raw_rounds, list) else 0
    if round_count == 0:
        round_count = max(
            (
                (team["won_rounds"] or 0) + (team["lost_rounds"] or 0)
                for team in teams.values()
            ),
            default=0,
        )

    players: list[PlayerMatchStats] = []
    raw_players = raw.get("players")
    if not isinstance(raw_players, list):
        raw_players = []

    for raw_player in raw_players:
        if not isinstance(raw_player, dict):
            continue
        name = _as_str(raw_player.get("name"))
        tag = _as_str(raw_player.get("tag"))
        if not name:
            continue
        riot_id = f"{name}#{tag}" if tag else name
        team_id = _as_str(raw_player.get("team_id"))
        team = teams.get(team_id, {})

        team_score = team.get("won_rounds")
        other_scores = [
            other.get("won_rounds")
            for other_id, other in teams.items()
            if other_id != team_id and other.get("won_rounds") is not None
        ]
        enemy_score = other_scores[0] if len(other_scores) == 1 else None

        team_won_rounds = team.get("won_rounds")
        team_lost_rounds = team.get("lost_rounds")
        if team_won_rounds is not None and team_lost_rounds is not None:
            rounds_played = team_won_rounds + team_lost_rounds
        else:
            rounds_played = round_count

        if (
            rounds_played > 0
            and team_score is not None
            and enemy_score is not None
            and team_score == enemy_score
        ):
            result = "Draw"
        elif team.get("won") is True:
            result = "Win"
        elif team.get("won") is False:
            result = "Loss"
        elif team_score is not None and enemy_score is not None:
            if team_score > enemy_score:
                result = "Win"
            elif team_score < enemy_score:
                result = "Loss"
            else:
                result = "Draw"
        else:
            result = "Unknown"

        stats = _as_dict(raw_player.get("stats"))
        damage = _as_dict(stats.get("damage"))
        kills = _as_int(stats.get("kills"))
        deaths = _as_int(stats.get("deaths"))
        assists = _as_int(stats.get("assists"))
        total_score = _as_int(stats.get("score"))
        headshots = _as_int(stats.get("headshots"))
        bodyshots = _as_int(stats.get("bodyshots"))
        legshots = _as_int(stats.get("legshots"))
        damage_dealt = _as_opt_int(damage.get("dealt"))
        if damage_dealt is None:
            damage_dealt = _as_opt_int(damage.get("made")) or 0
        damage_received = _as_opt_int(damage.get("received")) or 0

        shots = headshots + bodyshots + legshots
        headshot_pct = round(100 * headshots / shots, 1) if shots else None
        acs = round(total_score / rounds_played) if rounds_played > 0 else None
        adr = round(damage_dealt / rounds_played) if rounds_played > 0 else None
        tier = _as_str(_as_dict(raw_player.get("tier")).get("name")) or None

        players.append(
            PlayerMatchStats(
                riot_id=riot_id,
                riot_key=riot_id.casefold(),
                puuid=_as_str(raw_player.get("puuid")),
                name=name,
                tag=tag,
                agent=_as_str(_as_dict(raw_player.get("agent")).get("name"), "Unknown"),
                team_id=team_id,
                result=result,
                team_score=team_score,
                enemy_score=enemy_score,
                kills=kills,
                deaths=deaths,
                assists=assists,
                total_score=total_score,
                rounds=rounds_played,
                acs=acs,
                adr=adr,
                headshots=headshots,
                bodyshots=bodyshots,
                legshots=legshots,
                headshot_pct=headshot_pct,
                damage_dealt=damage_dealt,
                damage_received=damage_received,
                tier=tier,
                performance_score=_performance_from_raw(raw_player),
            )
        )

    if players and any(player.performance_score is None for player in players):
        estimates = estimate_performance_scores(players)
        players = [
            replace(player, performance_score=estimates[index])
            if player.performance_score is None
            else player
            for index, player in enumerate(players)
        ]

    return MatchSummary(
        match_id=match_id,
        map_name=map_name,
        queue_name=queue_name,
        started_at=started_at,
        started_at_ts=started_at_ts,
        region=region,
        is_completed=is_completed,
        rounds=round_count,
        players=tuple(players),
        queue_id=queue_id,
        mode_type=mode_type,
    )
