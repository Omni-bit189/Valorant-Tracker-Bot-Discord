from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

BASE_TS = 1_700_000_000


def iso(ts: int = BASE_TS) -> str:
    return (
        datetime.fromtimestamp(ts, tz=timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def make_player(
    puuid: str = "puuid-alice",
    name: str = "Alice",
    tag: str = "EU1",
    *,
    team_id: str = "Red",
    agent: str = "Jett",
    kills: int = 20,
    deaths: int = 15,
    assists: int = 5,
    total_score: int = 5000,
    headshots: int = 20,
    bodyshots: int = 50,
    legshots: int = 10,
    damage_dealt: int = 3200,
    damage_received: int = 2800,
    tier: str | None = "Diamond 2",
    performance: float | None = None,
) -> dict[str, Any]:
    raw = {
        "puuid": puuid,
        "name": name,
        "tag": tag,
        "team_id": team_id,
        "platform": "pc",
        "party_id": "party-1",
        "agent": {"id": "agent-id", "name": agent},
        "stats": {
            "score": total_score,
            "kills": kills,
            "deaths": deaths,
            "assists": assists,
            "headshots": headshots,
            "bodyshots": bodyshots,
            "legshots": legshots,
            "damage": {"dealt": damage_dealt, "received": damage_received},
        },
        "ability_casts": {
            "grenade": 1,
            "ability1": 2,
            "ability2": 3,
            "ultimate": 4,
        },
        "tier": {"id": 20, "name": tier} if tier else {"id": 0, "name": ""},
        "customization": {"card": "card", "title": "title"},
        "account_level": 100,
        "session_playtime_in_ms": 1000,
        "behavior": {
            "afk_rounds": 0,
            "friendly_fire": {"incoming": 0, "outgoing": 0},
            "rounds_in_spawn": 0,
        },
        "economy": {
            "spent": {"overall": 1000, "average": 100},
            "loadout_value": {"overall": 2000, "average": 200},
        },
    }
    if performance is not None:
        raw["performance"] = {"score": performance, "breakdown": {}}
    return raw


def make_match(
    match_id: str = "match-1",
    started_ts: int = BASE_TS,
    players: list[dict[str, Any]] | None = None,
    *,
    red_rounds: int = 13,
    blue_rounds: int = 9,
    map_name: str = "Ascent",
    queue_name: str = "Competitive",
    is_completed: bool = True,
) -> dict[str, Any]:
    if players is None:
        players = [
            make_player(),
            make_player(
                puuid="puuid-bob",
                name="Bob",
                tag="EU1",
                team_id="Blue",
                agent="Raze",
                kills=12,
                deaths=18,
                assists=3,
                total_score=3000,
                headshots=8,
                bodyshots=30,
                legshots=5,
                damage_dealt=2100,
                tier="Platinum 3",
            ),
        ]

    teams = [
        {
            "team_id": "Red",
            "won": red_rounds > blue_rounds,
            "rounds": {"won": red_rounds, "lost": blue_rounds},
        },
        {
            "team_id": "Blue",
            "won": blue_rounds > red_rounds,
            "rounds": {"won": blue_rounds, "lost": red_rounds},
        },
    ]
    return {
        "metadata": {
            "match_id": match_id,
            "map": {"id": "map-id", "name": map_name},
            "game_version": "test-version",
            "game_length_in_ms": 2_000_000,
            "started_at": iso(started_ts),
            "is_completed": is_completed,
            "queue": {
                "id": "competitive",
                "name": queue_name,
                "mode_type": "competitive",
            },
            "season": {"id": "season-id", "short": "V26A1"},
            "platform": "pc",
            "region": "eu",
            "cluster": "Frankfurt",
            "party_rr_penaltys": [],
        },
        "players": players,
        "observers": [],
        "coaches": [],
        "teams": teams,
        "rounds": [
            {
                "id": index,
                "result": "",
                "ceremony": "",
                "winning_team": "",
                "stats": [],
            }
            for index in range(red_rounds + blue_rounds)
        ],
        "kills": [],
    }
