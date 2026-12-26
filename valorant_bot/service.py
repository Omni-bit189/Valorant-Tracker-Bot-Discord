from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from .database import Database, TrackedPlayer
from .modes import is_mode_allowed
from .provider import HenrikDevClient, ProviderError, RateLimitError
from .stats import MatchSummary, RiotId, parse_match

logger = logging.getLogger(__name__)

RATE_LIMIT_RETRIES = 2

SendMatch = Callable[
    [int, int, MatchSummary, list[TrackedPlayer]], Awaitable[bool]
]


class TrackerService:
    """Fetches match history, stores it, and tracks which games are new."""

    def __init__(
        self,
        db: Database,
        provider: HenrikDevClient,
        *,
        history_limit: int = 10,
        poll_history_limit: int = 2,
    ) -> None:
        self.db = db
        self.provider = provider
        self.history_limit = history_limit
        self.poll_history_limit = poll_history_limit

    async def fetch_matches_for_identity(
        self,
        riot: RiotId,
        region: str,
        platform: str,
        *,
        size: int | None = None,
    ) -> list[MatchSummary]:
        raw_matches = await self.provider.fetch_recent_matches(
            riot.name,
            riot.tag,
            region,
            platform,
            size=size or self.history_limit,
        )
        summaries = [parse_match(raw) for raw in raw_matches]
        return [summary for summary in summaries if summary is not None]

    async def fetch_matches_for_tracked(
        self, tracked: TrackedPlayer, *, size: int | None = None
    ) -> list[MatchSummary]:
        raw_matches = await self.provider.fetch_recent_matches(
            tracked.name,
            tracked.tag,
            tracked.region,
            tracked.platform,
            size=size or self.history_limit,
        )
        summaries = [parse_match(raw) for raw in raw_matches]
        return [summary for summary in summaries if summary is not None]

    def record_history(self, guild_id: int, summaries: list[MatchSummary]) -> None:
        """Store existing games and mark them seen so they are not announced."""
        completed = [summary for summary in summaries if summary.is_completed]
        self.store_matches(guild_id, completed)
        self.db.mark_matches_processed(
            guild_id, [summary.match_id for summary in completed]
        )

    def store_matches(self, guild_id: int, summaries: list[MatchSummary]) -> None:
        allowed_modes = self.db.get_allowed_modes(guild_id)
        for summary in summaries:
            if not summary.is_completed:
                continue
            if not is_mode_allowed(summary, allowed_modes):
                continue
            self.db.save_match(guild_id, summary)

    async def _fetch_matches_with_retry(
        self,
        tracked: TrackedPlayer,
        *,
        fetch_cache: dict[tuple[str, str, str], list[MatchSummary]] | None = None,
    ) -> list[MatchSummary]:
        """Fetch one tracked player and wait out API rate limits.

        A poll fetches only ``poll_history_limit`` recent games. That keeps the
        request cost low. Results are reused across guilds in the same poll, and
        the player is retried when the per-minute API limit is reached.
        """
        cache_key = (tracked.riot_key, tracked.region, tracked.platform)
        if fetch_cache is not None and cache_key in fetch_cache:
            return fetch_cache[cache_key]

        attempt = 0
        while True:
            try:
                summaries = await self.fetch_matches_for_tracked(
                    tracked, size=self.poll_history_limit
                )
                if fetch_cache is not None:
                    fetch_cache[cache_key] = summaries
                return summaries
            except RateLimitError as exc:
                if attempt >= RATE_LIMIT_RETRIES:
                    raise
                attempt += 1
                delay = max(1.0, min(float(exc.retry_after or 60.0), 120.0))
                logger.warning(
                    "Rate limit reached for %s. Waiting %.0f seconds before retry %d of %d.",
                    tracked.riot_id,
                    delay,
                    attempt,
                    RATE_LIMIT_RETRIES,
                )
                await asyncio.sleep(delay)

    async def collect_new_matches(
        self,
        guild_id: int,
        *,
        fetch_cache: dict[tuple[str, str, str], list[MatchSummary]] | None = None,
    ) -> list[MatchSummary]:
        tracked_players = self.db.list_players(guild_id)
        if not tracked_players:
            return []

        tracked_keys = {player.riot_key for player in tracked_players}
        allowed_modes = self.db.get_allowed_modes(guild_id)
        fetched: dict[str, MatchSummary] = {}
        covered: set[str] = set()
        for tracked in tracked_players:
            if tracked.riot_key in covered:
                logger.info(
                    "Skipping %s: a new shared game already includes this player.",
                    tracked.riot_id,
                )
                continue
            try:
                summaries = await self._fetch_matches_with_retry(
                    tracked, fetch_cache=fetch_cache
                )
            except ProviderError as exc:
                logger.warning(
                    "Could not fetch matches for %s in guild %s: %s",
                    tracked.riot_id,
                    guild_id,
                    exc,
                )
                continue
            for summary in summaries:
                if not summary.is_completed:
                    continue
                if not is_mode_allowed(summary, allowed_modes):
                    self.db.mark_matches_processed(guild_id, [summary.match_id])
                    continue
                fetched.setdefault(summary.match_id, summary)
                if self.db.is_match_processed(guild_id, summary.match_id):
                    continue
                covered.update(
                    player.riot_key
                    for player in summary.players
                    if player.riot_key in tracked_keys
                    and player.riot_key != tracked.riot_key
                )

        new_matches: list[MatchSummary] = []
        for summary in fetched.values():
            self.db.save_match(guild_id, summary)
            if not any(player.riot_key in tracked_keys for player in summary.players):
                continue
            if self.db.is_match_processed(guild_id, summary.match_id):
                continue
            new_matches.append(summary)

        new_matches.sort(key=lambda item: (item.started_at_ts, item.match_id))
        return new_matches

    def tracked_in_match(
        self, guild_id: int, summary: MatchSummary
    ) -> list[TrackedPlayer]:
        keys = {player.riot_key for player in summary.players}
        return [
            player
            for player in self.db.list_players(guild_id)
            if player.riot_key in keys
        ]

    async def process_guild(
        self,
        guild_id: int,
        send_match: SendMatch,
        *,
        fetch_cache: dict[tuple[str, str, str], list[MatchSummary]] | None = None,
    ) -> int:
        new_matches = await self.collect_new_matches(guild_id, fetch_cache=fetch_cache)
        if not new_matches:
            return 0

        channel_id = self.db.get_channel(guild_id)
        delivered_count = 0
        for match in new_matches:
            tracked = self.tracked_in_match(guild_id, match)
            if not tracked or channel_id is None:
                self.db.mark_matches_processed(guild_id, [match.match_id])
                continue

            try:
                delivered = await send_match(guild_id, channel_id, match, tracked)
            except Exception:
                logger.exception(
                    "Could not announce match %s for guild %s",
                    match.match_id,
                    guild_id,
                )
                delivered = False

            if delivered:
                self.db.mark_matches_processed(guild_id, [match.match_id])
                delivered_count += 1
        return delivered_count

    async def poll_all(self, send_match: SendMatch) -> int:
        delivered_count = 0
        fetch_cache: dict[tuple[str, str, str], list[MatchSummary]] = {}
        for guild_id in self.db.list_guild_ids():
            try:
                delivered_count += await self.process_guild(
                    guild_id, send_match, fetch_cache=fetch_cache
                )
            except Exception:
                logger.exception("Polling failed for guild %s", guild_id)
        return delivered_count
