from __future__ import annotations

from valorant_bot.modes import (
    GAME_MODES,
    VALID_MODE_KEYS,
    is_mode_allowed,
    match_mode_keys,
)
from valorant_bot.stats import parse_match
from tests.helpers import make_match


def _deathmatch():
    raw = make_match(match_id="dm", queue_name="Deathmatch")
    raw["metadata"]["queue"]["id"] = "deathmatch"
    raw["metadata"]["queue"]["mode_type"] = "Deathmatch"
    summary = parse_match(raw)
    assert summary is not None
    return summary


def test_every_game_mode_has_a_unique_key_and_label():
    keys = [mode.key for mode in GAME_MODES]
    assert len(keys) == len(set(keys))
    assert tuple(keys) == VALID_MODE_KEYS
    assert all(mode.label for mode in GAME_MODES)
    assert "competitive" in keys
    assert "deathmatch" in keys
    assert "teamdeathmatch" in keys
    assert "swiftplay" in keys
    assert "premier" in keys
    assert "spikerush" in keys


def test_match_mode_keys_match_name_or_queue_id():
    match = parse_match(make_match())
    assert match is not None
    assert match_mode_keys(match) == {"competitive"}
    assert match_mode_keys(_deathmatch()) == {"deathmatch"}


def test_mode_filter_allows_every_mode_when_empty():
    match = parse_match(make_match())
    assert match is not None
    assert is_mode_allowed(match, None) is True
    assert is_mode_allowed(match, []) is True


def test_mode_filter_allows_and_blocks_known_modes():
    competitive = parse_match(make_match())
    assert competitive is not None
    deathmatch = _deathmatch()

    assert is_mode_allowed(competitive, ["competitive"]) is True
    assert is_mode_allowed(deathmatch, ["competitive"]) is False
    assert is_mode_allowed(deathmatch, ["deathmatch"]) is True
    assert is_mode_allowed(competitive, ["deathmatch", "swiftplay"]) is False


def test_mode_filter_blocks_unknown_modes_when_a_filter_is_set():
    raw = make_match(match_id="weird", queue_name="Mystery Mode")
    raw["metadata"]["queue"]["id"] = "mystery"
    raw["metadata"]["queue"]["mode_type"] = ""
    summary = parse_match(raw)
    assert summary is not None
    assert match_mode_keys(summary) == set()
    assert is_mode_allowed(summary, None) is True
    assert is_mode_allowed(summary, ["competitive"]) is False
