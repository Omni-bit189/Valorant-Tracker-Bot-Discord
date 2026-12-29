from __future__ import annotations

import pytest

from tests.helpers import BASE_TS, make_match, make_player
from valorant_bot.database import DuplicatePlayerError
from valorant_bot.stats import parse_match, parse_riot_id

ALICE = parse_riot_id("Alice#EU1")
BOB = parse_riot_id("Bob#EU1")
CAROL = parse_riot_id("Carol#EU1")
GUILD = 100


def _add_pair(db, guild_id=GUILD):
    alice = db.add_player(guild_id, ALICE, "eu", "pc", discord_user_id=111)
    bob = db.add_player(guild_id, BOB, "eu", "pc", discord_user_id=222)
    return alice, bob


def test_add_list_get_and_remove_player(db):
    alice = db.add_player(GUILD, ALICE, "eu", "pc", discord_user_id=111)
    assert alice.riot_id == "Alice#EU1"
    assert alice.riot_key == "alice#eu1"
    assert alice.region == "eu"
    assert alice.platform == "pc"
    assert alice.discord_user_id == 111
    assert alice.puuid is None

    assert db.get_player(GUILD, "alice#eu1") == alice
    assert db.list_players(GUILD) == [alice]
    assert db.list_players_for_discord_user(GUILD, 111) == [alice]
    assert db.list_players_for_discord_user(GUILD, 999) == []
    assert db.list_guild_ids() == [GUILD]
    assert db.get_player(GUILD + 1, "alice#eu1") is None

    with pytest.raises(DuplicatePlayerError):
        db.add_player(GUILD, ALICE, "eu", "pc")

    assert db.remove_player(GUILD, "alice#eu1") == alice
    assert db.remove_player(GUILD, "alice#eu1") is None
    assert db.list_players(GUILD) == []


def test_channel_setting_can_be_created_and_replaced(db):
    assert db.get_channel(GUILD) is None
    db.set_channel(GUILD, 555)
    assert db.get_channel(GUILD) == 555
    db.set_channel(GUILD, 666)
    assert db.get_channel(GUILD) == 666
    assert db.get_channel(GUILD + 1) is None


def test_processed_matches_are_idempotent(db):
    assert db.is_match_processed(GUILD, "m1") is False
    db.mark_matches_processed(GUILD, ["m1", "m2", "m2"])
    db.mark_matches_processed(GUILD, ["m1"])
    assert db.is_match_processed(GUILD, "m1") is True
    assert db.is_match_processed(GUILD, "m2") is True
    assert db.is_match_processed(GUILD, "m3") is False
    assert db.is_match_processed(GUILD + 1, "m1") is False


def test_save_match_stores_stats_and_updates_puuid(db):
    alice, bob = _add_pair(db)
    match = parse_match(make_match())
    assert match is not None

    assert db.save_match(GUILD, match) == 2
    assert db.get_player(GUILD, "alice#eu1").puuid == "puuid-alice"
    assert db.get_player(GUILD, "bob#eu1").puuid == "puuid-bob"
    assert alice.puuid is None
    assert bob.puuid is None

    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert [row.riot_id for row in rows] == ["Alice#EU1", "Bob#EU1"]
    top = rows[0]
    assert top.games == 1
    assert top.wins == 1
    assert top.kills == 20
    assert top.deaths == 15
    assert top.assists == 5
    assert top.win_rate == 100.0
    assert top.kd == pytest.approx(20 / 15)
    assert top.acs == pytest.approx(5000 / 22)
    assert top.adr == pytest.approx(3200 / 22)
    assert top.headshot_pct == pytest.approx(25.0)

    assert rows[1].wins == 0
    assert rows[1].win_rate == 0.0
    assert rows[1].acs == pytest.approx(3000 / 22)


def test_saving_same_match_twice_does_not_double_count(db):
    _add_pair(db)
    match = parse_match(make_match())
    assert match is not None
    db.save_match(GUILD, match)
    db.save_match(GUILD, match)
    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert [row.games for row in rows] == [1, 1]


def test_leaderboard_filters_by_days_and_current_tracked_players(db):
    _add_pair(db)
    db.add_player(GUILD, CAROL, "eu", "pc")
    now_ts = BASE_TS + 10
    recent = parse_match(make_match(match_id="recent", started_ts=BASE_TS))
    older = parse_match(
        make_match(match_id="older", started_ts=BASE_TS - 40 * 86400)
    )
    assert recent is not None and older is not None
    db.save_match(GUILD, recent)
    db.save_match(GUILD, older)

    last_30 = db.get_leaderboard(GUILD, 30, now_ts=now_ts)
    assert {row.riot_id for row in last_30} == {"Alice#EU1", "Bob#EU1"}
    assert all(row.games == 1 for row in last_30)

    last_365 = db.get_leaderboard(GUILD, 365, now_ts=now_ts)
    alice_row = next(row for row in last_365 if row.riot_id == "Alice#EU1")
    assert alice_row.games == 2
    assert alice_row.wins == 2
    assert alice_row.kills == 40

    db.remove_player(GUILD, "bob#eu1")
    after_remove = db.get_leaderboard(GUILD, 365, now_ts=now_ts)
    assert [row.riot_id for row in after_remove] == ["Alice#EU1"]


def test_update_player_changes_fields_and_keeps_stats_on_rename(db):
    alice, bob = _add_pair(db)
    match = parse_match(make_match())
    assert match is not None
    db.save_match(GUILD, match)

    updated = db.update_player(
        GUILD,
        "alice#eu1",
        region="na",
        platform="console",
        discord_user_id=222,
        update_member=True,
    )
    assert updated is not None
    assert updated.region == "na"
    assert updated.platform == "console"
    assert updated.discord_user_id == 222

    unlinked = db.update_player(GUILD, "alice#eu1", update_member=True)
    assert unlinked is not None
    assert unlinked.discord_user_id is None

    renamed = db.update_player(
        GUILD, "alice#eu1", riot=parse_riot_id("Alicia#EU1")
    )
    assert renamed is not None
    assert renamed.riot_id == "Alicia#EU1"
    assert renamed.puuid is None
    assert db.get_player(GUILD, "alice#eu1") is None
    leaderboard = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert {row.riot_id for row in leaderboard} == {"Alicia#EU1", "Bob#EU1"}
    assert next(row for row in leaderboard if row.riot_id == "Alicia#EU1").games == 1

    with pytest.raises(DuplicatePlayerError):
        db.update_player(GUILD, "alicia#eu1", riot=BOB)
    assert db.update_player(GUILD, "nobody#eu1", region="na") is None
    assert bob.riot_id == "Bob#EU1"


def test_allowed_modes_setting_can_be_saved_and_cleared(db):
    assert db.get_allowed_modes(GUILD) is None
    db.set_channel(GUILD, 555)
    db.set_allowed_modes(GUILD, ["Competitive", "deathmatch", "competitive"])
    assert db.get_allowed_modes(GUILD) == ["competitive", "deathmatch"]
    assert db.get_channel(GUILD) == 555

    db.set_allowed_modes(GUILD, [])
    assert db.get_allowed_modes(GUILD) is None
    assert db.get_channel(GUILD) == 555

    db.set_allowed_modes(GUILD, None)
    assert db.get_allowed_modes(GUILD) is None
    db.set_channel(GUILD, 666)
    assert db.get_channel(GUILD) == 666


def test_leaderboard_stores_and_sorts_average_performance_score(db):
    _add_pair(db)
    match = parse_match(
        make_match(
            players=[
                make_player(performance=150.2),
                make_player(
                    puuid="puuid-bob",
                    name="Bob",
                    tag="EU1",
                    team_id="Blue",
                    performance=410.8,
                ),
            ]
        )
    )
    assert match is not None
    db.save_match(GUILD, match)
    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert [row.riot_id for row in rows] == ["Bob#EU1", "Alice#EU1"]
    assert rows[0].average_performance == pytest.approx(411.0)
    assert rows[1].average_performance == pytest.approx(150.0)


def test_leaderboard_only_counts_competitive_matches(db):
    _add_pair(db)
    competitive = parse_match(make_match(match_id="comp"))
    unrated = parse_match(make_match(match_id="unrated", queue_name="Unrated"))
    assert competitive is not None and unrated is not None
    db.save_match(GUILD, competitive)
    db.save_match(GUILD, unrated)
    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert [(row.riot_id, row.games) for row in rows] == [
        ("Alice#EU1", 1),
        ("Bob#EU1", 1),
    ]


def test_comment_thresholds_are_saved_per_guild(db):
    assert db.get_comment_thresholds(GUILD) == (None, None)
    db.set_comment_thresholds(GUILD, high_threshold=350, low_threshold=250)
    assert db.get_comment_thresholds(GUILD) == (350, 250)
    db.set_comment_thresholds(GUILD, high_threshold=380)
    assert db.get_comment_thresholds(GUILD) == (380, 250)
    assert db.get_comment_thresholds(GUILD + 1) == (None, None)
    db.set_comment_thresholds(GUILD, high_threshold=999, low_threshold=-5)
    assert db.get_comment_thresholds(GUILD) == (500, 0)


def test_player_comments_can_be_added_listed_and_removed(db):
    first_id = db.add_player_comment(
        GUILD, "Alice#EU1", "high", "Great game!"
    )
    second_id = db.add_player_comment(
        GUILD, "alice#eu1", "low", "Rough game!"
    )
    db.add_player_comment(GUILD + 1, "Alice#EU1", "high", "Other server")
    assert first_id > 0
    assert second_id > first_id

    comments = db.list_player_comments(GUILD)
    assert [(c.riot_key, c.tier, c.comment) for c in comments] == [
        ("alice#eu1", "high", "Great game!"),
        ("alice#eu1", "low", "Rough game!"),
    ]
    assert len(db.list_player_comments(GUILD, "ALICE#EU1")) == 2

    assert db.remove_player_comments(GUILD, "alice#eu1", tier="high") == 1
    assert [c.tier for c in db.list_player_comments(GUILD)] == ["low"]
    assert db.remove_player_comments(
        GUILD, "alice#eu1", comment="Rough game!"
    ) == 1
    assert db.list_player_comments(GUILD) == []
    assert len(db.list_player_comments(GUILD + 1)) == 1


def test_save_match_ignores_incomplete_and_untracked_matches(db):
    alice = db.add_player(GUILD, ALICE, "eu", "pc")
    assert db.save_match(
        GUILD, parse_match(make_match(is_completed=False))
    ) == 0
    assert db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10) == []

    bob_only = parse_match(
        make_match(players=[make_player(puuid="bob", name="Bob", tag="EU1")])
    )
    assert bob_only is not None
    assert db.save_match(GUILD, bob_only) == 0
    assert db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10) == []

    shared = parse_match(make_match())
    assert shared is not None
    assert db.save_match(GUILD, shared) == 1
    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert [row.riot_id for row in rows] == ["Alice#EU1"]
    assert alice.puuid is None
