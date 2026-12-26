from __future__ import annotations

import pytest

from tests.helpers import BASE_TS, make_match, make_player
from valorant_bot.stats import RiotId, RiotIdError, parse_match, parse_riot_id


def test_parse_riot_id_keeps_display_form_and_makes_casefold_key():
    riot = parse_riot_id("  Alice#EU1  ")
    assert riot.display == "Alice#EU1"
    assert riot.key == "alice#eu1"
    assert riot.tracker_url == "https://tracker.gg/valorant/profile/riot/Alice%23EU1/overview"


def test_tracker_url_encodes_spaces_and_tags():
    riot = RiotId(name="Eric Draven", tag="tcr")
    assert (
        riot.tracker_url
        == "https://tracker.gg/valorant/profile/riot/Eric%20Draven%23tcr/overview"
    )


@pytest.mark.parametrize(
    "value",
    ["Alice", "#EU1", "Alice#", "Alice#EU 1", "Alice#EU1#extra", "  "],
)
def test_parse_riot_id_rejects_bad_values(value):
    with pytest.raises(RiotIdError):
        parse_riot_id(value)


def test_parse_match_extracts_player_stats_and_result():
    match = parse_match(make_match())
    assert match is not None
    assert match.match_id == "match-1"
    assert match.map_name == "Ascent"
    assert match.queue_name == "Competitive"
    assert match.region == "eu"
    assert match.is_completed is True
    assert match.rounds == 22
    assert match.started_at_ts == BASE_TS
    assert match.tracker_url == "https://tracker.gg/valorant/match/match-1"

    alice = match.players[0]
    assert alice.riot_id == "Alice#EU1"
    assert alice.riot_key == "alice#eu1"
    assert alice.puuid == "puuid-alice"
    assert alice.result == "Win"
    assert alice.team_score == 13
    assert alice.enemy_score == 9
    assert alice.kills == 20
    assert alice.deaths == 15
    assert alice.assists == 5
    assert alice.acs == 227
    assert alice.adr == 145
    assert alice.headshot_pct == 25.0
    assert alice.tier == "Diamond 2"
    assert alice.agent == "Jett"

    bob = match.players[1]
    assert bob.riot_id == "Bob#EU1"
    assert bob.result == "Loss"
    assert bob.team_score == 9
    assert bob.enemy_score == 13
    assert bob.acs == 136
    assert bob.headshot_pct == 18.6
    assert [player.riot_id for player in match.tracked_stats({"alice#eu1"})] == [
        "Alice#EU1"
    ]


def test_parse_match_handles_draw():
    match = parse_match(make_match(red_rounds=12, blue_rounds=12))
    assert match is not None
    assert {player.result for player in match.players} == {"Draw"}
    assert all(player.team_score == 12 for player in match.players)
    assert all(player.enemy_score == 12 for player in match.players)


def test_parse_match_marks_incomplete_game():
    match = parse_match(make_match(is_completed=False))
    assert match is not None
    assert match.is_completed is False


def test_parse_match_derives_result_when_team_won_flag_is_missing():
    raw = make_match()
    for team in raw["teams"]:
        team.pop("won")
    match = parse_match(raw)
    assert match is not None
    assert match.players[0].result == "Win"
    assert match.players[1].result == "Loss"


def test_parse_match_handles_missing_player_fields():
    raw = make_match(
        players=[
            {"name": "Bare", "tag": "EU1", "team_id": "Red"},
            {"tag": "NoName", "team_id": "Blue"},
        ]
    )
    match = parse_match(raw)
    assert match is not None
    assert len(match.players) == 1
    bare = match.players[0]
    assert bare.riot_id == "Bare#EU1"
    assert bare.kills == 0
    assert bare.acs == 0
    assert bare.adr == 0
    assert bare.headshot_pct is None
    assert bare.agent == "Unknown"
    assert bare.tier is None
    assert bare.result == "Win"


def test_parse_match_rejects_missing_metadata():
    assert parse_match({}) is None
    assert parse_match("not a dict") is None  # type: ignore[arg-type]


def test_tracker_url_quotes_special_match_id():
    match = parse_match(make_match(match_id="abc/def"))
    assert match is not None
    assert match.tracker_url == "https://tracker.gg/valorant/match/abc%2Fdef"


def test_parse_match_uses_riot_performance_score_when_present():
    raw = make_match(
        players=[
            make_player(performance=412.4),
            make_player(puuid="puuid-bob", name="Bob", tag="EU1", team_id="Blue", performance=150.6),
            make_player(puuid="puuid-dan", name="Dan", tag="EU1", team_id="Blue", performance=999),
        ]
    )
    match = parse_match(raw)
    assert match is not None
    assert [player.performance_score for player in match.players] == [412, 151, 500]


def test_parse_match_estimates_performance_score_when_api_value_is_missing():
    match = parse_match(make_match())
    assert match is not None
    alice, bob = match.players
    assert alice.performance_score is not None and bob.performance_score is not None
    assert 0 <= bob.performance_score < alice.performance_score <= 500


def test_parse_match_reads_queue_id_and_mode_type():
    match = parse_match(make_match())
    assert match is not None
    assert match.queue_id == "competitive"
    assert match.mode_type == "competitive"
    assert match.queue_name == "Competitive"
