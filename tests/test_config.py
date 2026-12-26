from __future__ import annotations

from pathlib import Path

import pytest

from valorant_bot.config import ConfigError, load_settings

ENV_KEYS = (
    "DISCORD_TOKEN",
    "HENRIK_API_KEY",
    "DEFAULT_REGION",
    "DEFAULT_PLATFORM",
    "POLL_INTERVAL_SECONDS",
    "HISTORY_LIMIT",
    "POLL_HISTORY_LIMIT",
    "DATABASE_PATH",
    "DATABASE_URL",
    "COMMENTS_FILE",
    "HOST",
    "PORT",
    "LOG_LEVEL",
    "HENRIK_API_BASE_URL",
)


def _clear_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_load_settings_uses_defaults_when_required_values_exist(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("DISCORD_TOKEN", "token")
    monkeypatch.setenv("HENRIK_API_KEY", "key")

    settings = load_settings(env_file=None)
    assert settings.discord_token == "token"
    assert settings.henrik_api_key == "key"
    assert settings.database_path == Path("data/valorant_tracker.db")
    assert settings.database_url is None
    assert settings.poll_interval_seconds == 300
    assert settings.default_region == "eu"
    assert settings.default_platform == "pc"
    assert settings.history_limit == 10
    assert settings.poll_history_limit == 2
    assert settings.provider_base_url == "https://api.henrikdev.xyz"
    assert settings.comments_file == Path("comments.txt")
    assert settings.health_host == "0.0.0.0"
    assert settings.health_port == 8080
    assert settings.log_level == "INFO"


def test_load_settings_reads_optional_values(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("DISCORD_TOKEN", "token")
    monkeypatch.setenv("HENRIK_API_KEY", "key")
    monkeypatch.setenv("DEFAULT_REGION", "NA")
    monkeypatch.setenv("DEFAULT_PLATFORM", "CONSOLE")
    monkeypatch.setenv("POLL_INTERVAL_SECONDS", "600")
    monkeypatch.setenv("HISTORY_LIMIT", "5")
    monkeypatch.setenv("POLL_HISTORY_LIMIT", "3")
    monkeypatch.setenv("DATABASE_PATH", "custom/bot.db")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/db")
    monkeypatch.setenv("COMMENTS_FILE", "custom/comments.txt")
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("HENRIK_API_BASE_URL", "http://127.0.0.1:9999/")

    settings = load_settings(env_file=None)
    assert settings.default_region == "na"
    assert settings.default_platform == "console"
    assert settings.poll_interval_seconds == 600
    assert settings.history_limit == 5
    assert settings.poll_history_limit == 3
    assert settings.database_path == Path("custom/bot.db")
    assert settings.database_url == "postgresql://user:pass@host/db"
    assert settings.comments_file == Path("custom/comments.txt")
    assert settings.health_host == "127.0.0.1"
    assert settings.health_port == 9000
    assert settings.log_level == "DEBUG"
    assert settings.provider_base_url == "http://127.0.0.1:9999"


def test_load_settings_treats_port_zero_as_unset(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("DISCORD_TOKEN", "token")
    monkeypatch.setenv("HENRIK_API_KEY", "key")
    monkeypatch.setenv("PORT", "0")
    assert load_settings(env_file=None).health_port == 8080


def test_load_settings_reports_missing_required_values(monkeypatch):
    _clear_env(monkeypatch)
    with pytest.raises(ConfigError, match="DISCORD_TOKEN"):
        load_settings(env_file=None)

    monkeypatch.setenv("DISCORD_TOKEN", "token")
    with pytest.raises(ConfigError, match="HENRIK_API_KEY"):
        load_settings(env_file=None)


@pytest.mark.parametrize(
    "key,value",
    [
        ("DEFAULT_REGION", "mars"),
        ("DEFAULT_PLATFORM", "mobile"),
        ("POLL_INTERVAL_SECONDS", "59"),
        ("POLL_INTERVAL_SECONDS", "soon"),
        ("HISTORY_LIMIT", "0"),
        ("HISTORY_LIMIT", "11"),
        ("POLL_HISTORY_LIMIT", "0"),
        ("POLL_HISTORY_LIMIT", "11"),
        ("PORT", "70000"),
        ("PORT", "http"),
        ("LOG_LEVEL", "LOUD"),
    ],
)
def test_load_settings_rejects_bad_optional_values(monkeypatch, key, value):
    _clear_env(monkeypatch)
    monkeypatch.setenv("DISCORD_TOKEN", "token")
    monkeypatch.setenv("HENRIK_API_KEY", "key")
    monkeypatch.setenv(key, value)
    with pytest.raises(ConfigError):
        load_settings(env_file=None)
