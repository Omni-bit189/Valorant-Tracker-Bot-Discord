from __future__ import annotations

import logging

import discord
from discord.ext import commands

from valorant_bot.cogs.tracker import TrackerCog
from valorant_bot.config import ConfigError, Settings, load_settings
from valorant_bot.database import Database
from valorant_bot.health import start_health_server
from valorant_bot.provider import HenrikDevClient
from valorant_bot.service import TrackerService

logger = logging.getLogger(__name__)


class ValorantTrackerBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.settings = settings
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
        # Start the health page first so Render sees an open port at boot.
        self._health_runner = await start_health_server(
            self, self.settings.health_host, self.settings.health_port
        )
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


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    bot = ValorantTrackerBot(settings)
    bot.run(settings.discord_token, log_handler=None)


if __name__ == "__main__":
    try:
        main()
    except ConfigError as exc:
        print(f"Configuration error: {exc}")
        raise SystemExit(1)
