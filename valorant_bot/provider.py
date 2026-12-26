from __future__ import annotations

import math
from typing import Any
from urllib.parse import quote

import aiohttp


class ProviderError(Exception):
    """Base error for match data provider failures."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class AccountNotFoundError(ProviderError):
    """The Riot ID was not found in the selected region."""


class ProviderAuthError(ProviderError):
    """The provider rejected the API key."""


class RateLimitError(ProviderError):
    """The provider rate limit was reached."""


def _error_message(payload: Any) -> str | None:
    if isinstance(payload, dict):
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                message = first.get("message")
                if isinstance(message, str) and message.strip():
                    return message.strip()
    return None


def _retry_after(headers: Any) -> float | None:
    for name in ("Retry-After", "X-RateLimit-Reset"):
        raw = headers.get(name)
        if raw is None:
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value >= 0:
            return value
    return None


class HenrikDevClient:
    """Small async client for the HenrikDev VALORANT v4 match history API."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.henrikdev.xyz",
        *,
        timeout: float = 30.0,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._session = session
        self._owns_session = session is None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            )
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    async def fetch_recent_matches(
        self,
        name: str,
        tag: str,
        region: str,
        platform: str = "pc",
        *,
        size: int = 10,
    ) -> list[dict[str, Any]]:
        session = await self._get_session()
        url = (
            f"{self._base_url}/valorant/v4/matches/"
            f"{quote(region.lower(), safe='')}/"
            f"{quote(platform.lower(), safe='')}/"
            f"{quote(name, safe='')}/"
            f"{quote(tag, safe='')}"
        )
        params = {"size": str(max(1, min(int(size), 10)))}
        headers = {"Authorization": self._api_key, "Accept": "application/json"}

        try:
            async with session.get(url, params=params, headers=headers) as response:
                status = response.status
                try:
                    payload = await response.json(content_type=None)
                except Exception:
                    payload = None

                if status == 200:
                    data = payload.get("data") if isinstance(payload, dict) else None
                    if not isinstance(data, list):
                        raise ProviderError(
                            "The match service returned an unexpected response."
                        )
                    return [item for item in data if isinstance(item, dict)]

                message = _error_message(payload) or (
                    f"The match service returned HTTP {status}."
                )
                if status == 404:
                    raise AccountNotFoundError(
                        "Riot ID not found in that region. Check the name, tag and region.",
                        status=status,
                    )
                if status == 429:
                    retry_after = _retry_after(response.headers)
                    if retry_after is not None:
                        message = (
                            "The Valorant data service rate limit was reached. "
                            f"Try again in about {math.ceil(retry_after)} seconds."
                        )
                    else:
                        message = (
                            "The Valorant data service rate limit was reached. "
                            "Try again shortly."
                        )
                    raise RateLimitError(
                        message, status=status, retry_after=retry_after
                    )
                if status in (401, 403):
                    raise ProviderAuthError(
                        "The HenrikDev API key was rejected. Check HENRIK_API_KEY.",
                        status=status,
                    )
                raise ProviderError(message, status=status)
        except ProviderError:
            raise
        except aiohttp.ClientError as exc:
            raise ProviderError(
                "Could not reach the Valorant data service. Check your internet connection."
            ) from exc
        except TimeoutError as exc:
            raise ProviderError(
                "The Valorant data service took too long to answer."
            ) from exc
