from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

import discord
from discord.ext import commands
from discord.utils import MISSING

from valorant_bot.cogs.tracker import TrackerCog
from valorant_bot.config import ConfigError, Settings, load_settings
from valorant_bot.database import Database
from valorant_bot.health import start_health_server
from valorant_bot.provider import HenrikDevClient
from valorant_bot.service import TrackerService

logger = logging.getLogger(__name__)

STARTUP_RETRY_INITIAL_SECONDS = 30
STARTUP_RETRY_MAX_SECONDS = 300
_BLOCK_MARKERS = ("1015", "rate limit", "too many requests", "cloudflare")


def is_temporary_login_block(exc: BaseException) -> bool:
    """Return True when a login error is a temporary Discord/Cloudflare block."""
    if isinstance(exc, discord.LoginFailure):
        text = str(exc).lower()
        if "improper token" in text:
            return False
        return any(marker in text for marker in _BLOCK_MARKERS)
    if isinstance(exc, discord.HTTPException):
        if exc.status == 429:
            return True
        if exc.status == 403:
            text = (getattr(exc, "text", "") or "").lower() + str(exc).lower()
            return any(marker in text for marker in _BLOCK_MARKERS)
    return False


async def run_with_startup_retry(
    bot: "ValorantTrackerBot",
    token: str,
    *,
    initial_delay: float = STARTUP_RETRY_INITIAL_SECONDS,
    max_delay: float = STARTUP_RETRY_MAX_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Log in and run the bot. Retry with a growing delay on a temporary block."""
    delay = initial_delay
    while True:
        bot.login_status = "starting"
        try:
            await bot.start(token)
            return
        except Exception as exc:
            if not is_temporary_login_block(exc):
                raise
            bot.login_status = "retrying"
            first_line = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            logger.warning(
                "Discord login is blocked for now (%.200s). Waiting %d s, then trying again.",
                first_line,
                int(delay),
            )
            try:
                await bot.http.close()
            except Exception:
                logger.debug("Could not close the HTTP session.", exc_info=True)
            # Closing the session also closes the shared connector, and the
            # next login would fail with "Session is closed". Use a new one.
            bot.http.connector = MISSING
            await sleep(delay)
            delay = min(delay * 2, max_delay)


class ValorantTrackerBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.settings = settings
        self.login_status = "starting"
        self._health_runner = None
        if settings.database_url:
            self.db = Database(url=settings.database_url)
        else:
            self.db = Database(settings.database_path)
        self.provider = HenrikDevClient(
            settings.henrik_api_key, settings.provider_base_url
        )
        self.service = TrackerService(
            self.db,
            self.provider,
            history_limit=settings.history_limit,
            poll_history_limit=settings.poll_history_limit,
        )

    async def setup_hook(self) -> None:
        # The health page starts before login and stays up across login retries.
        if self._health_runner is None:
            self._health_runner = await start_health_server(
                self, self.settings.health_host, self.settings.health_port
            )
        if self.get_cog("TrackerCog") is None:
            await self.add_cog(
                TrackerCog(self, self.db, self.service, self.settings)
            )
        synced = await self.tree.sync()
        logger.info("Synced %d slash command(s).", len(synced))

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (ID: %s).", self.user, self.user.id if self.user else "?")

    async def close(self) -> None:
        try:
            await self.provider.close()
        finally:
            if self._health_runner is not None:
                await self._health_runner.cleanup()
                self._health_runner = None
            self.db.close()
            await super().close()


def configure_logging(level: str) -> None:
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("discord").setLevel(logging.WARNING)


async def run_bot(bot: ValorantTrackerBot, token: str) -> None:
    # Open the health port first, so Render sees a live service even if
    # Discord login is blocked and must wait.
    bot._health_runner = await start_health_server(
        bot, bot.settings.health_host, bot.settings.health_port
    )
    try:
        await run_with_startup_retry(bot, token)
    finally:
        await bot.close()


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    bot = ValorantTrackerBot(settings)
    asyncio.run(run_bot(bot, settings.discord_token))


if __name__ == "__main__":
    try:
        main()
    except ConfigError as exc:
        print(f"Configuration error: {exc}")
        raise SystemExit(1)
