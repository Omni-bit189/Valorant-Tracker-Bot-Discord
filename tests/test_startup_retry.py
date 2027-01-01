from __future__ import annotations

import asyncio

import aiohttp
import discord
from discord.utils import MISSING

from bot import is_temporary_login_block, run_with_startup_retry
from valorant_bot.health import start_health_server


class FakeHTTP:
    def __init__(self) -> None:
        self.closed = 0
        self.connector = "old-connector"

    async def close(self) -> None:
        self.closed += 1
        self.connector = "closed-connector"


class FakeBot:
    def __init__(self, errors: list[BaseException]) -> None:
        self.errors = errors
        self.login_status = "starting"
        self.http = FakeHTTP()
        self.attempts = 0

    async def start(self, token: str) -> None:
        self.attempts += 1
        if self.errors:
            raise self.errors.pop(0)


def test_temporary_block_detection():
    assert is_temporary_login_block(
        discord.LoginFailure("Cloudflare error 1015: rate limited")
    )
    assert is_temporary_login_block(
        discord.LoginFailure("You are being rate limited")
    )
    assert not is_temporary_login_block(
        discord.LoginFailure("Improper token has been passed.")
    )
    assert not is_temporary_login_block(ValueError("boom"))


def test_retry_waits_and_keeps_bot_alive():
    async def run() -> None:
        bot = FakeBot(
            [
                discord.LoginFailure("Cloudflare 1015: You are being rate limited"),
                discord.LoginFailure("You are being rate limited"),
            ]
        )
        delays: list[float] = []

        async def fake_sleep(delay: float) -> None:
            delays.append(delay)

        await run_with_startup_retry(
            bot, "token", initial_delay=1, max_delay=4, sleep=fake_sleep
        )
        assert bot.attempts == 3
        assert delays == [1, 2]
        assert bot.http.closed == 2
        assert bot.http.connector is MISSING
        assert bot.login_status == "starting"

    asyncio.run(run())


def test_fatal_error_is_not_retried():
    async def run() -> None:
        bot = FakeBot([discord.LoginFailure("Improper token has been passed.")])
        delays: list[float] = []

        async def fake_sleep(delay: float) -> None:
            delays.append(delay)

        try:
            await run_with_startup_retry(
                bot, "token", initial_delay=1, max_delay=4, sleep=fake_sleep
            )
        except discord.LoginFailure:
            pass
        else:
            raise AssertionError("fatal error should be raised")
        assert bot.attempts == 1
        assert delays == []
        assert bot.http.closed == 0

    asyncio.run(run())


def test_health_page_shows_retrying():
    async def run() -> None:
        bot = FakeBot([])
        bot.login_status = "retrying"
        bot.user = None
        runner = await start_health_server(bot, "127.0.0.1", 0)
        try:
            port = runner.addresses[0][1]
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{port}/health") as resp:
                    assert resp.status == 200
                    assert await resp.json() == {
                        "status": "retrying",
                        "bot": "starting",
                    }
        finally:
            await runner.cleanup()

    asyncio.run(run())
