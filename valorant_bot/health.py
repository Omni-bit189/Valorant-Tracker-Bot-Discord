"""Small HTTP health page so a free Render web service stays awake."""

from __future__ import annotations

import logging
from typing import Any

from aiohttp import web

logger = logging.getLogger(__name__)


async def _health(request: web.Request) -> web.Response:
    bot = request.app.get("bot")
    user = getattr(bot, "user", None)
    if user:
        return web.json_response({"status": "ok", "bot": str(user)})
    retrying = getattr(bot, "login_status", None) == "retrying"
    return web.json_response(
        {"status": "retrying" if retrying else "ok", "bot": "starting"}
    )


def create_health_app(bot: Any = None) -> web.Application:
    app = web.Application()
    app["bot"] = bot
    app.router.add_get("/", _health)
    app.router.add_get("/health", _health)
    return app


async def start_health_server(
    bot: Any, host: str, port: int
) -> web.AppRunner:
    runner = web.AppRunner(create_health_app(bot), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()
    logger.info("Health page is ready on %s:%d (path /health).", host, port)
    return runner
