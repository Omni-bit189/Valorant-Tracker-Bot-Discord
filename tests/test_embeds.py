from __future__ import annotations

from tests.helpers import BASE_TS, make_match, make_player
from valorant_bot.comments import CommentBook, CommentPool
from valorant_bot.database import LeaderboardRow, TrackedPlayer
from valorant_bot.embeds import (
    COLOR_LOSS,
    COLOR_NEUTRAL,
    COLOR_WIN,
    build_leaderboard_embed,
    build_match_embed,
    build_recent_embed,
)
from valorant_bot.stats import parse_match, parse_riot_id

ALICE = parse_riot_id("Alice#EU1")
BOB = parse_riot_id("Bob#EU1")


def _tracked(riot, discord_user_id=None):
    return TrackedPlayer(
        id=1,
        guild_id=100,
        riot_id=riot.display,
        riot_key=riot.key,
        region="eu",
        platform="pc",
        discord_user_id=discord_user_id,
        puuid=None,
    )


def test_match_embed_for_a_win_shows_stats_and_tracker_link():
    match = parse_match(make_match())
    assert match is not None
    embed = build_match_embed(match, [_tracked(ALICE)])

    assert "Match won" in embed.title
    assert "Ascent" in embed.title
    assert "(13–9)" in embed.title
    assert embed.url == "https://tracker.gg/valorant/match/match-1"
    assert embed.colour == COLOR_WIN
    assert len(embed.fields) == 1
    field = embed.fields[0]
    assert field.name == "Alice#EU1"
    for expected in [
        "**Win** 13–9",
        "Jett",
        "Diamond 2",
        "20/15/5",
        "**227** ACS",
        "**145** ADR",
        "3,200 dmg",
        "25% HS",
        "/500** Score",
        "Tracker.gg profile",
    ]:
        assert expected in field.value
    assert "HenrikDev" in embed.footer.text
    assert embed.timestamp is not None
    assert int(embed.timestamp.timestamp()) == BASE_TS
    assert "Competitive" in embed.description


def test_match_embed_for_a_loss_uses_loss_colour():
    match = parse_match(make_match(red_rounds=8, blue_rounds=13))
    assert match is not None
    embed = build_match_embed(match, [_tracked(ALICE)])
    assert "Match lost" in embed.title
    assert embed.colour == COLOR_LOSS
    assert "**Loss** 8–13" in embed.fields[0].value


def test_match_embed_for_shared_game_with_opposite_results_is_neutral():
    match = parse_match(make_match())
    assert match is not None
    embed = build_match_embed(match, [_tracked(ALICE), _tracked(BOB)])
    assert "Match finished" in embed.title
    assert "(" not in embed.title
    assert embed.colour == COLOR_NEUTRAL
    assert [field.name for field in embed.fields] == ["Alice#EU1", "Bob#EU1"]
    assert "**Win** 13–9" in embed.fields[0].value
    assert "**Loss** 9–13" in embed.fields[1].value


def test_recent_embed_lists_games_for_one_player():
    match = parse_match(make_match(match_id="m2"))
    assert match is not None
    embed = build_recent_embed(_tracked(ALICE), [match])

    assert "Recent games" in embed.title
    assert "Alice#EU1" in embed.title
    assert embed.url == "https://tracker.gg/valorant/profile/riot/Alice%23EU1/overview"
    assert len(embed.fields) == 1
    field = embed.fields[0]
    assert "Ascent" in field.name
    assert "Competitive" in field.name
    assert "13–9" in field.name
    assert "20/15/5" in field.value
    assert "**227** ACS" in field.value
    assert "/500** Score" in field.value
    assert "Open on tracker.gg" in field.value
    assert "https://tracker.gg/valorant/match/m2" in field.value


def test_recent_embed_handles_no_games():
    embed = build_recent_embed(_tracked(ALICE), [])
    assert "No recent completed games" in embed.description
    assert embed.fields == []
    assert embed.url is not None


def test_leaderboard_embed_formats_rows_and_empty_state():
    empty = build_leaderboard_embed([], 30)
    assert "No completed games" in empty.description

    row = LeaderboardRow(
        riot_id="Alice#EU1",
        discord_user_id=111,
        games=10,
        wins=6,
        kills=150,
        deaths=100,
        assists=40,
        total_score=22000,
        total_rounds=100,
        headshots=80,
        shots=250,
        damage=15000,
    )
    embed = build_leaderboard_embed([row], 30)
    assert "last 30 day(s)" in embed.title
    assert "Competitive games only" in embed.description
    assert len(embed.fields) == 1
    field = embed.fields[0]
    assert field.name == "🥇 #1 Alice#EU1"
    for expected in ["10 games", "60% win rate", "K/D 1.50", "ACS 220", "ADR 150", "HS 32%"]:
        assert expected in field.value
    assert "Avg Score" not in field.value

    scored_row = LeaderboardRow(
        riot_id="Bob#EU1",
        discord_user_id=222,
        games=10,
        wins=6,
        kills=150,
        deaths=100,
        assists=40,
        total_score=22000,
        total_rounds=100,
        headshots=80,
        shots=250,
        damage=15000,
        total_performance=2460,
        performance_games=10,
    )
    scored = build_leaderboard_embed([scored_row], 30)
    assert "Avg Score 246" in scored.fields[0].value


def test_leaderboard_embed_marks_top_three_with_medals():
    rows = [
        LeaderboardRow(
            riot_id=f"Player{i}#EU1",
            discord_user_id=None,
            games=1,
            wins=1,
            kills=10,
            deaths=5,
            assists=2,
            total_score=2000,
            total_rounds=20,
            headshots=10,
            shots=20,
            damage=2000,
        )
        for i in range(1, 5)
    ]
    embed = build_leaderboard_embed(rows, 30)
    assert [field.name for field in embed.fields] == [
        "🥇 #1 Player1#EU1",
        "🥈 #2 Player2#EU1",
        "🥉 #3 Player3#EU1",
        "#4 Player4#EU1",
    ]


def test_match_embed_adds_comments_for_extreme_scores():
    raw = make_match(
        players=[
            make_player(performance=450),
            make_player(
                puuid="puuid-bob",
                name="Bob",
                tag="EU1",
                team_id="Blue",
                performance=120,
            ),
        ]
    )
    match = parse_match(raw)
    assert match is not None
    comments = CommentBook(high=("Great game!",), low=("Rough game.",))
    embed = build_match_embed(
        match, [_tracked(ALICE), _tracked(BOB)], comments=comments
    )
    assert "Great game!" in embed.fields[0].value
    assert "Rough game." in embed.fields[1].value


def test_match_embed_uses_member_specific_comment_first():
    match = parse_match(make_match(players=[make_player(performance=460)]))
    assert match is not None
    comments = CommentBook(
        high=("Generic high",),
        players={"alice#eu1": CommentPool(high=("Player high",))},
        members={111: CommentPool(high=("Member high",))},
    )
    embed = build_match_embed(
        match, [_tracked(ALICE, discord_user_id=111)], comments=comments
    )
    assert "Member high" in embed.fields[0].value
    assert "Generic high" not in embed.fields[0].value
    assert "Player high" not in embed.fields[0].value


def test_match_embed_uses_player_comment_without_member_section():
    match = parse_match(make_match(players=[make_player(performance=150)]))
    assert match is not None
    comments = CommentBook(
        low=("Generic low",),
        players={"alice#eu1": CommentPool(low=("Player low",))},
    )
    embed = build_match_embed(match, [_tracked(ALICE)], comments=comments)
    assert "Player low" in embed.fields[0].value


def test_match_embed_shows_kast_first_bloods_and_first_deaths():
    alice = {
        "puuid": "puuid-alice",
        "name": "Alice",
        "tag": "EU1",
        "team": "Red",
    }
    bob = {
        "puuid": "puuid-bob",
        "name": "Bob",
        "tag": "EU1",
        "team": "Blue",
    }
    raw = make_match(red_rounds=1, blue_rounds=0)
    raw["rounds"] = [{"id": 0, "first_blood": alice, "stats": []}]
    raw["kills"] = [
        {
            "round": 0,
            "time_in_round_in_ms": 1000,
            "killer": alice,
            "victim": bob,
            "assistants": [],
        }
    ]
    match = parse_match(raw)
    assert match is not None
    embed = build_match_embed(match, [_tracked(ALICE)])
    value = embed.fields[0].value
    assert "**100%** KAST" in value
    assert "**1** First Bloods" in value
    assert "**0** First Deaths" in value
