from __future__ import annotations

import random
from pathlib import Path

from valorant_bot.comments import (
    CommentBook,
    CommentPool,
    apply_guild_comments,
    load_comments,
    parse_comments,
)

SAMPLE = """
# Comment file
[settings]
high_threshold = 420
low_threshold = 180

[high]
Great game!
Another great game!

[low]
Rough game!

[member:123456789012345678:high]
Alice special high

[member:123456789012345678:low]
Alice special low

[player:Bob#EU1:high]
Bob special high

[player:bob#eu1:low]
Bob special low
"""


def test_parse_comments_reads_thresholds_and_all_sections():
    book = parse_comments(SAMPLE)
    assert book.high_threshold == 420
    assert book.low_threshold == 180
    assert book.high == ("Great game!", "Another great game!")
    assert book.low == ("Rough game!",)
    assert book.members[123456789012345678].high == ("Alice special high",)
    assert book.members[123456789012345678].low == ("Alice special low",)
    assert book.players["bob#eu1"].high == ("Bob special high",)
    assert book.players["bob#eu1"].low == ("Bob special low",)


def test_pick_uses_strict_thresholds():
    book = CommentBook(high=("High!",), low=("Low!",))
    assert book.pick(401, riot_key="alice#eu1") == "High!"
    assert book.pick(400, riot_key="alice#eu1") is None
    assert book.pick(200, riot_key="alice#eu1") is None
    assert book.pick(199, riot_key="alice#eu1") == "Low!"
    assert book.pick(300, riot_key="alice#eu1") is None
    assert book.pick(None, riot_key="alice#eu1") is None


def test_pick_prefers_member_comment_then_player_comment_then_general():
    book = CommentBook(
        high=("General high",),
        low=("General low",),
        players={"alice#eu1": CommentPool(high=("Player high",))},
        members={
            111: CommentPool(high=("Member high",)),
            222: CommentPool(low=("Member low",)),
        },
    )
    assert book.pick(450, riot_key="alice#eu1", discord_user_id=111) == "Member high"
    assert book.pick(450, riot_key="alice#eu1", discord_user_id=222) == "Player high"
    assert book.pick(450, riot_key="alice#eu1") == "Player high"
    assert book.pick(450, riot_key="bob#eu1", discord_user_id=222) == "General high"
    assert book.pick(120, riot_key="bob#eu1", discord_user_id=222) == "Member low"
    assert (
        book.pick(120, riot_key="bob#eu1", discord_user_id=222, rng=random.Random(1))
        == "Member low"
    )


def test_pick_returns_none_when_tier_has_no_comments():
    book = CommentBook(high=("High only",))
    assert book.pick(120, riot_key="alice#eu1") is None


def test_parse_comments_ignores_bad_sections_and_bad_thresholds():
    book = parse_comments(
        "[settings]\nhigh_threshold = nope\nlow_threshold = 900\n"
        "[member:notanid:high]\nIgnored\n[player:Alice#EU1:mid]\nIgnored\n"
        "[unknown]\nIgnored\n[high]\nKept\n"
    )
    assert book.high_threshold == 400
    assert book.low_threshold == 500
    assert book.high == ("Kept",)
    assert book.members == {}
    assert book.players == {}


def test_load_comments_reads_file_and_falls_back_when_missing(tmp_path):
    path = tmp_path / "my_comments.txt"
    path.write_text("[high]\nCustom high\n", encoding="utf-8")
    book = load_comments(path)
    assert book.high == ("Custom high",)

    fallback = load_comments(tmp_path / "missing.txt")
    assert fallback.high
    assert fallback.low
    assert fallback.high_threshold == 400
    assert fallback.low_threshold == 200


def test_apply_guild_comments_overrides_thresholds_and_player_pools():
    base = CommentBook(
        high=("General high",),
        low=("General low",),
        players={"alice#eu1": CommentPool(high=("File high",))},
        high_threshold=400,
        low_threshold=200,
    )
    custom = [
        {
            "riot_key": "alice#eu1",
            "tier": "high",
            "comment": "Discord high",
        },
        {
            "riot_key": "alice#eu1",
            "tier": "low",
            "comment": "Discord low",
        },
    ]
    book = apply_guild_comments(
        base,
        high_threshold=350,
        low_threshold=250,
        player_comments=custom,
    )
    assert book.high_threshold == 350
    assert book.low_threshold == 250
    assert book.players["alice#eu1"].high == ("Discord high", "File high")
    assert book.players["alice#eu1"].low == ("Discord low",)
    assert book.high == ("General high",)


def test_shipped_comments_file_is_valid():
    path = Path(__file__).resolve().parents[1] / "comments.txt"
    book = load_comments(path)
    assert book.high
    assert book.low
    assert book.high_threshold == 400
    assert book.low_threshold == 200
