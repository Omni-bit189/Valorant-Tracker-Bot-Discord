from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

VALID_REGIONS = ("na", "eu", "ap", "kr", "br", "latam")
VALID_PLATFORMS = ("pc", "console")
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class ConfigError(ValueError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    discord_token: str
    henrik_api_key: str
    database_path: Path = Path("data/valorant_tracker.db")
    database_url: str | None = None
    poll_interval_seconds: int = 300
    default_region: str = "eu"
    default_platform: str = "pc"
    history_limit: int = 10
    poll_history_limit: int = 2
    provider_base_url: str = "https://api.henrikdev.xyz"
    comments_file: Path = Path("comments.txt")
    health_host: str = "0.0.0.0"
    health_port: int = 8080
    log_level: str = "INFO"


def _read_int(name: str, default: int, minimum: int, maximum: int | None = None) -> int:
    raw = os.getenv(name, "").strip() or str(default)
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, not {raw!r}.") from exc
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise ConfigError(f"{name} must be at least {minimum}.")
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _read_port(name: str, default: int) -> int:
    # Some shells export PORT=0. Treat 0 or an empty value as not set.
    raw = os.getenv(name, "").strip()
    if not raw or raw == "0":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, not {raw!r}.") from exc
    if not 1 <= value <= 65535:
        raise ConfigError(f"{name} must be between 1 and 65535.")
    return value


def load_settings(env_file: str | Path | None = ".env") -> Settings:
    if env_file is not None:
        load_dotenv(env_file)

    token = os.getenv("DISCORD_TOKEN", "").strip()
    api_key = os.getenv("HENRIK_API_KEY", "").strip()
    missing = []
    if not token:
        missing.append("DISCORD_TOKEN")
    if not api_key:
        missing.append("HENRIK_API_KEY")
    if missing:
        raise ConfigError(
            "Missing required value(s) in .env: " + ", ".join(missing) + ". See .env.example."
        )

    region = (os.getenv("DEFAULT_REGION", "eu").strip() or "eu").lower()
    if region not in VALID_REGIONS:
        raise ConfigError(
            f"DEFAULT_REGION must be one of {', '.join(VALID_REGIONS)}."
        )

    platform = (os.getenv("DEFAULT_PLATFORM", "pc").strip() or "pc").lower()
    if platform not in VALID_PLATFORMS:
        raise ConfigError(
            f"DEFAULT_PLATFORM must be one of {', '.join(VALID_PLATFORMS)}."
        )

    log_level = (os.getenv("LOG_LEVEL", "INFO").strip() or "INFO").upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigError(
            f"LOG_LEVEL must be one of {', '.join(VALID_LOG_LEVELS)}."
        )

    database_path = Path(
        os.getenv("DATABASE_PATH", "data/valorant_tracker.db").strip()
        or "data/valorant_tracker.db"
    )
    database_url = os.getenv("DATABASE_URL", "").strip() or None
    base_url = (
        os.getenv("HENRIK_API_BASE_URL", "https://api.henrikdev.xyz").strip()
        or "https://api.henrikdev.xyz"
    ).rstrip("/")
    comments_file = Path(
        os.getenv("COMMENTS_FILE", "comments.txt").strip() or "comments.txt"
    )
    health_host = os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0"

    return Settings(
        discord_token=token,
        henrik_api_key=api_key,
        database_path=database_path,
        database_url=database_url,
        poll_interval_seconds=_read_int("POLL_INTERVAL_SECONDS", 300, 60, 86400),
        default_region=region,
        default_platform=platform,
        history_limit=_read_int("HISTORY_LIMIT", 10, 1, 10),
        poll_history_limit=_read_int("POLL_HISTORY_LIMIT", 2, 1, 10),
        provider_base_url=base_url,
        comments_file=comments_file,
        health_host=health_host,
        health_port=_read_port("PORT", 8080),
        log_level=log_level,
    )
