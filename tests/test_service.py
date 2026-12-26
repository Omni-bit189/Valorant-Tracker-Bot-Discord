from __future__ import annotations

import pytest

from tests.helpers import BASE_TS, make_match, make_player
from valorant_bot.provider import ProviderError, RateLimitError
from valorant_bot.service import TrackerService
from valorant_bot.stats import parse_match, parse_riot_id

GUILD = 100
CHANNEL = 555


class FakeProvider:
    def __init__(self) -> None:
        self.matches: dict[tuple[str, str], list[dict]] = {}
        self.failures: dict[tuple[str, str], Exception] = {}
        self.calls: list[tuple[str, str, str, str, int]] = []

    async def fetch_recent_matches(
        self,
        name: str,
        tag: str,
        region: str,
        platform: str = "pc",
        *,
        size: int = 10,
    ) -> list[dict]:
        key = (name.casefold(), tag.casefold())
        self.calls.append((name, tag, region, platform, size))
        if key in self.failures:
            raise self.failures[key]
        return list(self.matches.get(key, []))


@pytest.fixture
def provider():
    return FakeProvider()


@pytest.fixture
def service(db, provider):
    return TrackerService(db, provider, history_limit=10)


def _add_alice(db):
    return db.add_player(GUILD, parse_riot_id("Alice#EU1"), "eu", "pc", discord_user_id=111)


def _add_bob(db):
    return db.add_player(GUILD, parse_riot_id("Bob#EU1"), "eu", "pc", discord_user_id=222)


async def test_record_history_stores_games_and_marks_them_seen(db, service, provider):
    _add_alice(db)
    provider.matches[("alice", "eu1")] = [make_match(match_id="old")]
    tracked = db.get_player(GUILD, "alice#eu1")

    summaries = await service.fetch_matches_for_tracked(tracked)
    assert provider.calls[-1] == ("Alice", "EU1", "eu", "pc", 10)
    service.record_history(GUILD, summaries)

    assert db.is_match_processed(GUILD, "old") is True
    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert rows[0].games == 1
    assert await service.collect_new_matches(GUILD) == []


async def test_shared_new_game_is_announced_once_for_both_members(db, service, provider):
    _add_alice(db)
    _add_bob(db)
    old = make_match(match_id="old", started_ts=BASE_TS - 3600)
    new = make_match(match_id="new", started_ts=BASE_TS)
    provider.matches[("alice", "eu1")] = [new, old]
    provider.matches[("bob", "eu1")] = [new, old]

    old_summary = parse_match(old)
    assert old_summary is not None
    service.record_history(GUILD, [old_summary])
    db.set_channel(GUILD, CHANNEL)

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((guild_id, channel_id, match.match_id, tracked))
        return True

    assert await service.process_guild(GUILD, send) == 1
    assert len(sent) == 1
    guild_id, channel_id, match_id, tracked = sent[0]
    assert (guild_id, channel_id, match_id) == (GUILD, CHANNEL, "new")
    assert [player.riot_id for player in tracked] == ["Alice#EU1", "Bob#EU1"]
    assert db.is_match_processed(GUILD, "new") is True

    assert await service.process_guild(GUILD, send) == 0
    assert len(sent) == 1

    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)
    assert all(row.games == 2 for row in rows)


async def test_no_channel_marks_game_seen_without_announcing(db, service, provider):
    _add_alice(db)
    provider.matches[("alice", "eu1")] = [make_match(match_id="m1")]

    calls = 0

    async def send(guild_id, channel_id, match, tracked):
        nonlocal calls
        calls += 1
        return True

    assert await service.process_guild(GUILD, send) == 0
    assert calls == 0
    assert db.is_match_processed(GUILD, "m1") is True
    assert db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)[0].games == 1

    db.set_channel(GUILD, CHANNEL)
    assert await service.process_guild(GUILD, send) == 0
    assert calls == 0


async def test_failed_send_is_retried_on_next_poll(db, service, provider):
    _add_alice(db)
    db.set_channel(GUILD, CHANNEL)
    provider.matches[("alice", "eu1")] = [make_match(match_id="m1")]

    attempts = 0

    async def send(guild_id, channel_id, match, tracked):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("Discord is down")
        return True

    assert await service.process_guild(GUILD, send) == 0
    assert attempts == 1
    assert db.is_match_processed(GUILD, "m1") is False

    assert await service.process_guild(GUILD, send) == 1
    assert attempts == 2
    assert db.is_match_processed(GUILD, "m1") is True


async def test_provider_error_for_one_player_does_not_stop_the_other(
    db, service, provider
):
    _add_alice(db)
    _add_bob(db)
    db.set_channel(GUILD, CHANNEL)
    provider.failures[("alice", "eu1")] = ProviderError("service unavailable")
    bob = make_player(puuid="puuid-bob", name="Bob", tag="EU1", team_id="Red")
    provider.matches[("bob", "eu1")] = [make_match(match_id="m1", players=[bob])]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((match.match_id, [player.riot_id for player in tracked]))
        return True

    assert await service.poll_all(send) == 1
    assert sent == [("m1", ["Bob#EU1"])]
    assert {call[0] for call in provider.calls} == {"Alice", "Bob"}


async def test_store_matches_saves_stats_without_marking_seen(db, service, provider):
    tracked = _add_alice(db)
    provider.matches[("alice", "eu1")] = [make_match(match_id="m1")]

    summaries = await service.fetch_matches_for_tracked(tracked, size=3)
    assert provider.calls[-1] == ("Alice", "EU1", "eu", "pc", 3)
    service.store_matches(GUILD, summaries)

    assert db.is_match_processed(GUILD, "m1") is False
    assert db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 10)[0].games == 1
    assert [match.match_id for match in await service.collect_new_matches(GUILD)] == [
        "m1"
    ]


async def test_rate_limited_player_is_retried_and_later_players_are_checked(
    db, service, provider, monkeypatch
):
    _add_alice(db)
    _add_bob(db)
    db.set_channel(GUILD, CHANNEL)
    alice_match = make_match(
        match_id="m1", players=[make_player(name="Alice", tag="EU1")]
    )
    bob = make_player(puuid="puuid-bob", name="Bob", tag="EU1", team_id="Red")
    bob_match = make_match(match_id="m2", players=[bob])
    provider.matches[("alice", "eu1")] = [alice_match]
    provider.matches[("bob", "eu1")] = [bob_match]

    original_fetch = provider.fetch_recent_matches
    alice_calls = 0

    async def flaky_fetch(name, tag, region, platform="pc", *, size=10):
        nonlocal alice_calls
        if name == "Alice":
            alice_calls += 1
            if alice_calls == 1:
                raise RateLimitError("rate limited", status=429, retry_after=5.0)
        return await original_fetch(name, tag, region, platform, size=size)

    provider.fetch_recent_matches = flaky_fetch
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr("valorant_bot.service.asyncio.sleep", fake_sleep)

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append(match.match_id)
        return True

    assert await service.process_guild(GUILD, send) == 2
    assert sent == ["m1", "m2"]
    assert alice_calls == 2
    assert sleeps == [5.0]


async def test_poll_fetches_only_the_configured_recent_games(db, service, provider):
    _add_alice(db)
    provider.matches[("alice", "eu1")] = [make_match(match_id="m1")]

    await service.collect_new_matches(GUILD)

    assert provider.calls[-1] == ("Alice", "EU1", "eu", "pc", 2)


async def test_new_shared_game_skips_other_player_and_posts_one_card(
    db, service, provider
):
    _add_alice(db)
    _add_bob(db)
    db.set_channel(GUILD, CHANNEL)
    shared = make_match(match_id="shared")
    provider.matches[("alice", "eu1")] = [shared]
    provider.matches[("bob", "eu1")] = [shared]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((match.match_id, [player.riot_id for player in tracked]))
        return True

    assert await service.process_guild(GUILD, send) == 1
    assert sent == [("shared", ["Alice#EU1", "Bob#EU1"])]
    assert {call[0] for call in provider.calls} == {"Alice"}


async def test_skipped_player_is_checked_again_on_the_next_poll(
    db, service, provider
):
    _add_alice(db)
    _add_bob(db)
    db.set_channel(GUILD, CHANNEL)
    shared = make_match(match_id="shared", started_ts=BASE_TS)
    bob = make_player(puuid="puuid-bob", name="Bob", tag="EU1", team_id="Red")
    solo = make_match(match_id="solo", started_ts=BASE_TS + 600, players=[bob])
    provider.matches[("alice", "eu1")] = [shared]
    provider.matches[("bob", "eu1")] = [solo, shared]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((match.match_id, [player.riot_id for player in tracked]))
        return True

    assert await service.process_guild(GUILD, send) == 1
    assert sent == [("shared", ["Alice#EU1", "Bob#EU1"])]

    assert await service.process_guild(GUILD, send) == 1
    assert sent == [
        ("shared", ["Alice#EU1", "Bob#EU1"]),
        ("solo", ["Bob#EU1"]),
    ]


async def test_same_player_in_two_guilds_is_fetched_once_per_poll(
    db, service, provider
):
    db.add_player(1, parse_riot_id("Alice#EU1"), "eu", "pc")
    db.add_player(2, parse_riot_id("Alice#EU1"), "eu", "pc")
    db.set_channel(1, 501)
    db.set_channel(2, 502)
    alice = make_player(name="Alice", tag="EU1", team_id="Red")
    provider.matches[("alice", "eu1")] = [
        make_match(match_id="m1", players=[alice])
    ]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((guild_id, channel_id, match.match_id))
        return True

    assert await service.poll_all(send) == 2
    assert sent == [(1, 501, "m1"), (2, 502, "m1")]
    assert [call[0] for call in provider.calls] == ["Alice"]


def _deathmatch_match(match_id: str, started_ts: int = BASE_TS):
    raw = make_match(match_id=match_id, started_ts=started_ts, queue_name="Deathmatch")
    raw["metadata"]["queue"]["id"] = "deathmatch"
    raw["metadata"]["queue"]["mode_type"] = "Deathmatch"
    return raw


async def test_mode_filter_posts_only_allowed_modes_and_skips_storing_others(
    db, service, provider
):
    _add_alice(db)
    db.set_channel(GUILD, CHANNEL)
    db.set_allowed_modes(GUILD, ["competitive"])
    competitive = make_match(match_id="comp", started_ts=BASE_TS)
    deathmatch = _deathmatch_match("dm", started_ts=BASE_TS + 60)
    provider.matches[("alice", "eu1")] = [deathmatch, competitive]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append(match.match_id)
        return True

    assert await service.process_guild(GUILD, send) == 1
    assert sent == ["comp"]
    assert db.is_match_processed(GUILD, "dm") is True
    rows = db.get_leaderboard(GUILD, 30, now_ts=BASE_TS + 100)
    alice_row = next(row for row in rows if row.riot_id == "Alice#EU1")
    assert alice_row.games == 1


async def test_mode_filter_can_track_only_deathmatch(db, service, provider):
    _add_alice(db)
    db.set_channel(GUILD, CHANNEL)
    db.set_allowed_modes(GUILD, ["deathmatch"])
    competitive = make_match(match_id="comp", started_ts=BASE_TS)
    deathmatch = _deathmatch_match("dm", started_ts=BASE_TS + 60)
    provider.matches[("alice", "eu1")] = [deathmatch, competitive]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append(match.match_id)
        return True

    assert await service.process_guild(GUILD, send) == 1
    assert sent == ["dm"]


async def test_disallowed_shared_game_does_not_skip_the_other_player(
    db, service, provider
):
    _add_alice(db)
    _add_bob(db)
    db.set_channel(GUILD, CHANNEL)
    db.set_allowed_modes(GUILD, ["competitive"])
    shared_dm = _deathmatch_match("shared-dm", started_ts=BASE_TS)
    bob = make_player(puuid="puuid-bob", name="Bob", tag="EU1", team_id="Red")
    solo = make_match(
        match_id="solo-comp",
        started_ts=BASE_TS + 60,
        players=[bob],
    )
    provider.matches[("alice", "eu1")] = [shared_dm]
    provider.matches[("bob", "eu1")] = [solo, shared_dm]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((match.match_id, [player.riot_id for player in tracked]))
        return True

    assert await service.process_guild(GUILD, send) == 1
    assert sent == [("solo-comp", ["Bob#EU1"])]
    assert {call[0] for call in provider.calls} == {"Alice", "Bob"}
    assert db.is_match_processed(GUILD, "shared-dm") is True


async def test_poll_all_handles_multiple_guilds(db, service, provider):
    db.add_player(1, parse_riot_id("Alice#EU1"), "eu", "pc")
    db.add_player(2, parse_riot_id("Bob#EU1"), "eu", "pc")
    db.set_channel(1, 501)
    db.set_channel(2, 502)
    provider.matches[("alice", "eu1")] = [make_match(match_id="m1")]
    bob = make_player(puuid="puuid-bob", name="Bob", tag="EU1", team_id="Red")
    provider.matches[("bob", "eu1")] = [make_match(match_id="m2", players=[bob])]

    sent = []

    async def send(guild_id, channel_id, match, tracked):
        sent.append((guild_id, channel_id, match.match_id))
        return True

    assert await service.poll_all(send) == 2
    assert sent == [(1, 501, "m1"), (2, 502, "m2")]
