from __future__ import annotations

import asyncio

import aiohttp

from valorant_bot.health import start_health_server


def test_health_page_returns_ok():
    async def run() -> None:
        runner = await start_health_server(None, "127.0.0.1", 0)
        try:
            port = runner.addresses[0][1]
            base = f"http://127.0.0.1:{port}"
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{base}/health") as response:
                    assert response.status == 200
                    assert await response.json() == {
                        "status": "ok",
                        "bot": "starting",
                    }
                async with session.get(f"{base}/") as response:
                    assert response.status == 200
        finally:
            await runner.cleanup()

    asyncio.run(run())
