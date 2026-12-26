from __future__ import annotations

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from tests.helpers import make_match
from valorant_bot.provider import (
    AccountNotFoundError,
    HenrikDevClient,
    ProviderAuthError,
    ProviderError,
    RateLimitError,
)


def test_error_message_is_empty_for_non_error_payload():
    from valorant_bot.provider import _error_message

    assert _error_message({"status": 200}) is None
    assert _error_message({"errors": []}) is None
    assert _error_message("nope") is None


async def test_fetch_recent_matches_sends_key_and_encodes_identity():
    seen = {}

    async def handler(request: web.Request) -> web.Response:
        seen["raw_path"] = request.raw_path
        seen["auth"] = request.headers.get("Authorization")
        seen["accept"] = request.headers.get("Accept")
        seen["size"] = request.query.get("size")
        seen["name"] = request.match_info["name"]
        return web.json_response({"status": 200, "data": [make_match()]})

    app = web.Application()
    app.router.add_get(
        "/valorant/v4/matches/{affinity}/{platform}/{name}/{tag}", handler
    )

    async with TestServer(app) as server:
        base_url = str(server.make_url("")).rstrip("/")
        client = HenrikDevClient("test-key", base_url)
        try:
            matches = await client.fetch_recent_matches(
                "Eric Draven", "tcr", "EU", "PC", size=5
            )
        finally:
            await client.close()

    assert len(matches) == 1
    assert matches[0]["metadata"]["match_id"] == "match-1"
    assert seen["auth"] == "test-key"
    assert seen["accept"] == "application/json"
    assert seen["size"] == "5"
    assert seen["name"] == "Eric Draven"
    assert "/valorant/v4/matches/eu/pc/Eric%20Draven/tcr" in seen["raw_path"]


async def test_fetch_recent_matches_caps_size_at_ten():
    seen = {}

    async def handler(request: web.Request) -> web.Response:
        seen["size"] = request.query.get("size")
        return web.json_response({"status": 200, "data": []})

    app = web.Application()
    app.router.add_get(
        "/valorant/v4/matches/{affinity}/{platform}/{name}/{tag}", handler
    )
    async with TestServer(app) as server:
        client = HenrikDevClient("test-key", str(server.make_url("")).rstrip("/"))
        try:
            assert await client.fetch_recent_matches("A", "EU1", "eu", size=99) == []
        finally:
            await client.close()

    assert seen["size"] == "10"


async def test_provider_maps_http_errors():
    responses = [
        (404, {"errors": [{"message": "not found"}]}, {}),
        (429, {"errors": [{"message": "slow down"}]}, {"Retry-After": "7"}),
        (401, {"errors": [{"message": "bad key"}]}, {}),
        (400, {"errors": [{"message": "bad region"}]}, {}),
    ]

    async def handler(request: web.Request) -> web.Response:
        status, payload, headers = responses.pop(0)
        return web.json_response(payload, status=status, headers=headers)

    app = web.Application()
    app.router.add_get(
        "/valorant/v4/matches/{affinity}/{platform}/{name}/{tag}", handler
    )
    async with TestServer(app) as server:
        client = HenrikDevClient("test-key", str(server.make_url("")).rstrip("/"))
        try:
            with pytest.raises(AccountNotFoundError):
                await client.fetch_recent_matches("A", "EU1", "eu")

            with pytest.raises(RateLimitError) as limit_error:
                await client.fetch_recent_matches("A", "EU1", "eu")
            assert limit_error.value.status == 429
            assert limit_error.value.retry_after == 7.0
            assert "7 seconds" in str(limit_error.value)

            with pytest.raises(ProviderAuthError):
                await client.fetch_recent_matches("A", "EU1", "eu")

            with pytest.raises(ProviderError) as request_error:
                await client.fetch_recent_matches("A", "EU1", "eu")
            assert "bad region" in str(request_error.value)
            assert request_error.value.status == 400
        finally:
            await client.close()


async def test_provider_rejects_unexpected_response_shape():
    async def handler(request: web.Request) -> web.Response:
        return web.json_response({"status": 200, "data": {"not": "a list"}})

    app = web.Application()
    app.router.add_get(
        "/valorant/v4/matches/{affinity}/{platform}/{name}/{tag}", handler
    )
    async with TestServer(app) as server:
        client = HenrikDevClient("test-key", str(server.make_url("")).rstrip("/"))
        try:
            with pytest.raises(ProviderError, match="unexpected"):
                await client.fetch_recent_matches("A", "EU1", "eu")
        finally:
            await client.close()
            await client.close()
