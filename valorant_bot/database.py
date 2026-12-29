from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row

from .stats import MatchSummary, RiotId

_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)


class _PostgresConnection:
    """Adapter so the rest of the code uses the same SQL for both DBs."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._in_transaction = False
        self._conn = self._connect()

    def _connect(self) -> Any:
        # Neon's pooled URL uses PgBouncer. Prepared statements can fail with
        # transaction pooling, so turn them off for this small bot.
        return psycopg.connect(
            self._url,
            row_factory=dict_row,
            autocommit=True,
            prepare_threshold=None,
            connect_timeout=15,
        )

    def _reconnect(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
        self._conn = self._connect()

    @staticmethod
    def _sql(sql: str) -> str:
        return sql.replace("?", "%s")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> Any:
        # A statement outside a `with` block is a single read. After an idle
        # disconnect it is safe to reconnect and run it once more.
        try:
            return self._conn.execute(self._sql(sql), tuple(params))
        except psycopg.OperationalError:
            if self._in_transaction:
                raise
            self._reconnect()
            return self._conn.execute(self._sql(sql), tuple(params))

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> None:
        with self._conn.cursor() as cursor:
            cursor.executemany(self._sql(sql), seq)

    def executescript(self, script: str) -> None:
        with self._conn.cursor() as cursor:
            cursor.execute(script)

    def __enter__(self) -> "_PostgresConnection":
        # Neon closes idle connections when its compute sleeps. Check the link
        # before a transaction, so the whole block uses one live connection.
        try:
            self._conn.execute("SELECT 1")
        except psycopg.OperationalError:
            self._reconnect()
        self._conn.execute("BEGIN")
        self._in_transaction = True
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._in_transaction = False
        if exc_type is None:
            self._conn.execute("COMMIT")
            return
        try:
            self._conn.execute("ROLLBACK")
        except psycopg.OperationalError:
            pass

    def close(self) -> None:
        self._conn.close()


class DuplicatePlayerError(Exception):
    """Raised when a Riot ID is already tracked in the server."""


@dataclass(frozen=True)
class TrackedPlayer:
    id: int
    guild_id: int
    riot_id: str
    riot_key: str
    region: str
    platform: str
    discord_user_id: int | None
    puuid: str | None

    @property
    def name(self) -> str:
        return self.riot_id.rsplit("#", 1)[0]

    @property
    def tag(self) -> str:
        parts = self.riot_id.rsplit("#", 1)
        return parts[1] if len(parts) == 2 else ""


@dataclass(frozen=True)
class PlayerComment:
    id: int
    guild_id: int
    riot_key: str
    tier: str
    comment: str


@dataclass(frozen=True)
class LeaderboardRow:
    riot_id: str
    discord_user_id: int | None
    games: int
    wins: int
    kills: int
    deaths: int
    assists: int
    total_score: int
    total_rounds: int
    headshots: int
    shots: int
    damage: int
    total_performance: int = 0
    performance_games: int = 0

    @property
    def average_performance(self) -> float | None:
        if not self.performance_games:
            return None
        return self.total_performance / self.performance_games

    @property
    def win_rate(self) -> float:
        return 100 * self.wins / self.games if self.games else 0.0

    @property
    def kd(self) -> float:
        return self.kills / self.deaths if self.deaths else float(self.kills)

    @property
    def acs(self) -> float | None:
        return self.total_score / self.total_rounds if self.total_rounds else None

    @property
    def adr(self) -> float | None:
        return self.damage / self.total_rounds if self.total_rounds else None

    @property
    def headshot_pct(self) -> float | None:
        return 100 * self.headshots / self.shots if self.shots else None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS guild_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER,
    allowed_modes TEXT,
    comment_high_threshold INTEGER,
    comment_low_threshold INTEGER,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tracked_players (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    riot_id TEXT NOT NULL,
    riot_key TEXT NOT NULL,
    region TEXT NOT NULL,
    platform TEXT NOT NULL,
    discord_user_id INTEGER,
    puuid TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(guild_id, riot_key)
);

CREATE TABLE IF NOT EXISTS processed_matches (
    guild_id INTEGER NOT NULL,
    match_id TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, match_id)
);

CREATE TABLE IF NOT EXISTS matches (
    guild_id INTEGER NOT NULL,
    match_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    started_at_ts INTEGER NOT NULL,
    map_name TEXT NOT NULL,
    queue_name TEXT NOT NULL,
    rounds INTEGER NOT NULL,
    PRIMARY KEY (guild_id, match_id)
);

CREATE TABLE IF NOT EXISTS player_matches (
    guild_id INTEGER NOT NULL,
    match_id TEXT NOT NULL,
    riot_key TEXT NOT NULL,
    riot_id TEXT NOT NULL,
    puuid TEXT,
    agent TEXT NOT NULL,
    team_id TEXT,
    result TEXT NOT NULL,
    team_score INTEGER,
    enemy_score INTEGER,
    kills INTEGER NOT NULL,
    deaths INTEGER NOT NULL,
    assists INTEGER NOT NULL,
    score INTEGER NOT NULL,
    rounds INTEGER NOT NULL,
    acs INTEGER,
    adr INTEGER,
    headshots INTEGER NOT NULL,
    bodyshots INTEGER NOT NULL,
    legshots INTEGER NOT NULL,
    damage_dealt INTEGER NOT NULL,
    damage_received INTEGER NOT NULL,
    tier TEXT,
    performance_score INTEGER,
    PRIMARY KEY (guild_id, match_id, riot_key)
);

CREATE INDEX IF NOT EXISTS idx_player_matches_guild_riot
    ON player_matches(guild_id, riot_key);
CREATE INDEX IF NOT EXISTS idx_tracked_players_discord
    ON tracked_players(guild_id, discord_user_id);

CREATE TABLE IF NOT EXISTS player_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    riot_key TEXT NOT NULL,
    tier TEXT NOT NULL,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_player_comments_guild_riot
    ON player_comments(guild_id, riot_key);
"""

# Discord IDs do not fit in a 32-bit INTEGER, so Postgres uses BIGINT.
_POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS guild_config (
    guild_id BIGINT PRIMARY KEY,
    channel_id BIGINT,
    allowed_modes TEXT,
    comment_high_threshold INTEGER,
    comment_low_threshold INTEGER,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tracked_players (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    riot_id TEXT NOT NULL,
    riot_key TEXT NOT NULL,
    region TEXT NOT NULL,
    platform TEXT NOT NULL,
    discord_user_id BIGINT,
    puuid TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(guild_id, riot_key)
);

CREATE TABLE IF NOT EXISTS processed_matches (
    guild_id BIGINT NOT NULL,
    match_id TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, match_id)
);

CREATE TABLE IF NOT EXISTS matches (
    guild_id BIGINT NOT NULL,
    match_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    started_at_ts BIGINT NOT NULL,
    map_name TEXT NOT NULL,
    queue_name TEXT NOT NULL,
    rounds INTEGER NOT NULL,
    PRIMARY KEY (guild_id, match_id)
);

CREATE TABLE IF NOT EXISTS player_matches (
    guild_id BIGINT NOT NULL,
    match_id TEXT NOT NULL,
    riot_key TEXT NOT NULL,
    riot_id TEXT NOT NULL,
    puuid TEXT,
    agent TEXT NOT NULL,
    team_id TEXT,
    result TEXT NOT NULL,
    team_score INTEGER,
    enemy_score INTEGER,
    kills INTEGER NOT NULL,
    deaths INTEGER NOT NULL,
    assists INTEGER NOT NULL,
    score INTEGER NOT NULL,
    rounds INTEGER NOT NULL,
    acs INTEGER,
    adr INTEGER,
    headshots INTEGER NOT NULL,
    bodyshots INTEGER NOT NULL,
    legshots INTEGER NOT NULL,
    damage_dealt INTEGER NOT NULL,
    damage_received INTEGER NOT NULL,
    tier TEXT,
    performance_score INTEGER,
    PRIMARY KEY (guild_id, match_id, riot_key)
);

CREATE INDEX IF NOT EXISTS idx_player_matches_guild_riot
    ON player_matches(guild_id, riot_key);
CREATE INDEX IF NOT EXISTS idx_tracked_players_discord
    ON tracked_players(guild_id, discord_user_id);

CREATE TABLE IF NOT EXISTS player_comments (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    riot_key TEXT NOT NULL,
    tier TEXT NOT NULL,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_player_comments_guild_riot
    ON player_comments(guild_id, riot_key);
"""


class Database:
    def __init__(
        self,
        path: str | Path | None = None,
        *,
        url: str | None = None,
    ) -> None:
        """Open a Postgres database when url is given, else a SQLite file."""
        self._is_postgres = bool(url)
        if self._is_postgres:
            self.path: Path | None = None
            self._conn: Any = _PostgresConnection(str(url))
        else:
            if path is None:
                path = "data/valorant_tracker.db"
            self.path = Path(path)
            if str(self.path) != ":memory:":
                self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path), timeout=30)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._create_schema()
        self._closed = False

    def _create_schema(self) -> None:
        schema = _POSTGRES_SCHEMA if self._is_postgres else _SQLITE_SCHEMA
        with self._conn:
            self._conn.executescript(schema)
        self._ensure_column("guild_config", "allowed_modes", "TEXT")
        self._ensure_column("guild_config", "comment_high_threshold", "INTEGER")
        self._ensure_column("guild_config", "comment_low_threshold", "INTEGER")
        self._ensure_column("player_matches", "performance_score", "INTEGER")

    def _ensure_column(self, table: str, column: str, column_type: str) -> None:
        if self._is_postgres:
            row = self._conn.execute(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = ? AND column_name = ?
                """,
                (table, column),
            ).fetchone()
            found = row is not None
        else:
            found = column in {
                row["name"]
                for row in self._conn.execute(
                    f"PRAGMA table_info({table})"
                ).fetchall()
            }
        if found:
            return
        with self._conn:
            self._conn.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {column_type}"
            )

    def close(self) -> None:
        if self._closed:
            return
        self._conn.close()
        self._closed = True

    @staticmethod
    def _row_to_player(row: sqlite3.Row) -> TrackedPlayer:
        return TrackedPlayer(
            id=row["id"],
            guild_id=row["guild_id"],
            riot_id=row["riot_id"],
            riot_key=row["riot_key"],
            region=row["region"],
            platform=row["platform"],
            discord_user_id=row["discord_user_id"],
            puuid=row["puuid"],
        )

    def add_player(
        self,
        guild_id: int,
        riot: RiotId,
        region: str,
        platform: str,
        *,
        discord_user_id: int | None = None,
    ) -> TrackedPlayer:
        try:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO tracked_players
                        (guild_id, riot_id, riot_key, region, platform,
                         discord_user_id, puuid, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (
                        guild_id,
                        riot.display,
                        riot.key,
                        region.lower(),
                        platform.lower(),
                        discord_user_id,
                        _utc_now(),
                    ),
                )
        except _INTEGRITY_ERRORS as exc:
            raise DuplicatePlayerError(
                f"{riot.display} is already tracked in this server."
            ) from exc
        player = self.get_player(guild_id, riot.key)
        if player is None:
            raise RuntimeError("Failed to read the newly tracked player.")
        return player

    def remove_player(self, guild_id: int, riot_key: str) -> TrackedPlayer | None:
        player = self.get_player(guild_id, riot_key)
        if player is None:
            return None
        with self._conn:
            self._conn.execute(
                "DELETE FROM tracked_players WHERE guild_id = ? AND riot_key = ?",
                (guild_id, riot_key),
            )
        return player

    def get_player(self, guild_id: int, riot_key: str) -> TrackedPlayer | None:
        row = self._conn.execute(
            "SELECT * FROM tracked_players WHERE guild_id = ? AND riot_key = ?",
            (guild_id, riot_key),
        ).fetchone()
        return self._row_to_player(row) if row else None

    def update_player(
        self,
        guild_id: int,
        riot_key: str,
        *,
        riot: RiotId | None = None,
        region: str | None = None,
        platform: str | None = None,
        discord_user_id: int | None = None,
        update_member: bool = False,
    ) -> TrackedPlayer | None:
        """Change a tracked player's Riot ID, region, platform or member link."""
        current = self.get_player(guild_id, riot_key)
        if current is None:
            return None

        new_riot_key = riot.key if riot is not None else current.riot_key
        new_riot_id = riot.display if riot is not None else current.riot_id
        new_region = (region or current.region).lower()
        new_platform = (platform or current.platform).lower()
        new_member = (
            discord_user_id if update_member else current.discord_user_id
        )
        renamed = new_riot_key != current.riot_key
        new_puuid = None if renamed else current.puuid

        if renamed and self.get_player(guild_id, new_riot_key) is not None:
            raise DuplicatePlayerError(
                f"{new_riot_id} is already tracked in this server."
            )

        try:
            with self._conn:
                if renamed:
                    self._conn.execute(
                        """
                        UPDATE player_matches SET riot_key = ?, riot_id = ?
                        WHERE guild_id = ? AND riot_key = ?
                        """,
                        (new_riot_key, new_riot_id, guild_id, current.riot_key),
                    )
                self._conn.execute(
                    """
                    UPDATE tracked_players
                    SET riot_id = ?, riot_key = ?, region = ?, platform = ?,
                        discord_user_id = ?, puuid = ?
                    WHERE guild_id = ? AND id = ?
                    """,
                    (
                        new_riot_id,
                        new_riot_key,
                        new_region,
                        new_platform,
                        new_member,
                        new_puuid,
                        guild_id,
                        current.id,
                    ),
                )
        except _INTEGRITY_ERRORS as exc:
            raise DuplicatePlayerError(
                f"{new_riot_id} is already tracked in this server."
            ) from exc
        return self.get_player(guild_id, new_riot_key)

    def list_players(self, guild_id: int) -> list[TrackedPlayer]:
        rows = self._conn.execute(
            "SELECT * FROM tracked_players WHERE guild_id = ? ORDER BY id",
            (guild_id,),
        ).fetchall()
        return [self._row_to_player(row) for row in rows]

    def list_players_for_discord_user(
        self, guild_id: int, discord_user_id: int
    ) -> list[TrackedPlayer]:
        rows = self._conn.execute(
            """
            SELECT * FROM tracked_players
            WHERE guild_id = ? AND discord_user_id = ?
            ORDER BY id
            """,
            (guild_id, discord_user_id),
        ).fetchall()
        return [self._row_to_player(row) for row in rows]

    def list_guild_ids(self) -> list[int]:
        rows = self._conn.execute(
            "SELECT DISTINCT guild_id FROM tracked_players ORDER BY guild_id"
        ).fetchall()
        return [int(row["guild_id"]) for row in rows]

    def set_channel(self, guild_id: int, channel_id: int) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO guild_config (guild_id, channel_id, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    channel_id = excluded.channel_id,
                    updated_at = excluded.updated_at
                """,
                (guild_id, channel_id, _utc_now()),
            )

    def get_channel(self, guild_id: int) -> int | None:
        row = self._conn.execute(
            "SELECT channel_id FROM guild_config WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        if row is None or row["channel_id"] is None:
            return None
        return int(row["channel_id"])

    def set_allowed_modes(
        self, guild_id: int, modes: Iterable[str] | None
    ) -> None:
        """Save the game modes to track. None or empty means all modes."""
        cleaned = sorted(
            {
                mode.strip().lower()
                for mode in (modes or [])
                if mode and mode.strip()
            }
        )
        value = json.dumps(cleaned) if cleaned else None
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO guild_config (guild_id, allowed_modes, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    allowed_modes = excluded.allowed_modes,
                    updated_at = excluded.updated_at
                """,
                (guild_id, value, _utc_now()),
            )

    def get_allowed_modes(self, guild_id: int) -> list[str] | None:
        row = self._conn.execute(
            "SELECT allowed_modes FROM guild_config WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        if row is None or not row["allowed_modes"]:
            return None
        try:
            modes = json.loads(row["allowed_modes"])
        except (TypeError, ValueError):
            return None
        if not isinstance(modes, list):
            return None
        cleaned = [str(mode).lower() for mode in modes if mode]
        return cleaned or None

    def set_comment_thresholds(
        self,
        guild_id: int,
        high_threshold: int | None = None,
        low_threshold: int | None = None,
    ) -> None:
        """Save server-specific comment thresholds in the 0-500 score range."""
        if high_threshold is None and low_threshold is None:
            return
        current_high, current_low = self.get_comment_thresholds(guild_id)
        if high_threshold is not None:
            current_high = max(0, min(500, int(high_threshold)))
        if low_threshold is not None:
            current_low = max(0, min(500, int(low_threshold)))
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO guild_config
                    (guild_id, comment_high_threshold, comment_low_threshold,
                     updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    comment_high_threshold = excluded.comment_high_threshold,
                    comment_low_threshold = excluded.comment_low_threshold,
                    updated_at = excluded.updated_at
                """,
                (guild_id, current_high, current_low, _utc_now()),
            )

    def get_comment_thresholds(
        self, guild_id: int
    ) -> tuple[int | None, int | None]:
        row = self._conn.execute(
            """
            SELECT comment_high_threshold, comment_low_threshold
            FROM guild_config WHERE guild_id = ?
            """,
            (guild_id,),
        ).fetchone()
        if row is None:
            return None, None
        high = row["comment_high_threshold"]
        low = row["comment_low_threshold"]
        return (
            int(high) if high is not None else None,
            int(low) if low is not None else None,
        )

    def add_player_comment(
        self,
        guild_id: int,
        riot_key: str,
        tier: str,
        comment: str,
    ) -> int:
        tier_value = tier.strip().lower()
        if tier_value not in ("high", "low"):
            raise ValueError("Comment tier must be 'high' or 'low'.")
        comment_value = comment.strip()
        if not comment_value:
            raise ValueError("Comment text cannot be empty.")
        key = riot_key.strip().casefold()
        row = self._conn.execute(
            """
            INSERT INTO player_comments
                (guild_id, riot_key, tier, comment, created_at)
            VALUES (?, ?, ?, ?, ?)
            RETURNING id
            """,
            (guild_id, key, tier_value, comment_value, _utc_now()),
        ).fetchone()
        return int(row["id"]) if row is not None else 0

    def list_player_comments(
        self,
        guild_id: int,
        riot_key: str | None = None,
    ) -> list[PlayerComment]:
        if riot_key is None:
            rows = self._conn.execute(
                """
                SELECT id, guild_id, riot_key, tier, comment
                FROM player_comments
                WHERE guild_id = ?
                ORDER BY id
                """,
                (guild_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, guild_id, riot_key, tier, comment
                FROM player_comments
                WHERE guild_id = ? AND riot_key = ?
                ORDER BY id
                """,
                (guild_id, riot_key.strip().casefold()),
            ).fetchall()
        return [
            PlayerComment(
                id=int(row["id"]),
                guild_id=int(row["guild_id"]),
                riot_key=str(row["riot_key"]),
                tier=str(row["tier"]),
                comment=str(row["comment"]),
            )
            for row in rows
        ]

    def remove_player_comments(
        self,
        guild_id: int,
        riot_key: str,
        *,
        tier: str | None = None,
        comment: str | None = None,
    ) -> int:
        clauses = ["guild_id = ?", "riot_key = ?"]
        params: list[Any] = [guild_id, riot_key.strip().casefold()]
        if tier is not None:
            tier_value = tier.strip().lower()
            if tier_value not in ("high", "low"):
                raise ValueError("Comment tier must be 'high' or 'low'.")
            clauses.append("tier = ?")
            params.append(tier_value)
        if comment is not None:
            clauses.append("comment = ?")
            params.append(comment.strip())
        sql = "DELETE FROM player_comments WHERE " + " AND ".join(clauses)
        with self._conn:
            cursor = self._conn.execute(sql, params)
            return max(0, int(cursor.rowcount or 0))

    def is_match_processed(self, guild_id: int, match_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM processed_matches WHERE guild_id = ? AND match_id = ?",
            (guild_id, match_id),
        ).fetchone()
        return row is not None

    def mark_matches_processed(
        self, guild_id: int, match_ids: Iterable[str]
    ) -> None:
        ids = [match_id for match_id in match_ids if match_id]
        if not ids:
            return
        now = _utc_now()
        with self._conn:
            self._conn.executemany(
                """
                INSERT INTO processed_matches
                    (guild_id, match_id, processed_at)
                VALUES (?, ?, ?)
                ON CONFLICT DO NOTHING
                """,
                [(guild_id, match_id, now) for match_id in ids],
            )

    def save_match(self, guild_id: int, match: MatchSummary) -> int:
        """Save one completed match and its tracked participants' stats.

        Returns the number of tracked participants saved.
        """
        if not match.is_completed:
            return 0
        tracked = self.list_players(guild_id)
        by_key = {player.riot_key: player for player in tracked}
        participants = [
            player for player in match.players if player.riot_key in by_key
        ]
        if not participants:
            return 0

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO matches
                    (guild_id, match_id, started_at, started_at_ts,
                     map_name, queue_name, rounds)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, match_id) DO UPDATE SET
                    started_at = excluded.started_at,
                    started_at_ts = excluded.started_at_ts,
                    map_name = excluded.map_name,
                    queue_name = excluded.queue_name,
                    rounds = excluded.rounds
                """,
                (
                    guild_id,
                    match.match_id,
                    match.started_at,
                    match.started_at_ts,
                    match.map_name,
                    match.queue_name,
                    match.rounds,
                ),
            )
            for player in participants:
                tracked_player = by_key[player.riot_key]
                self._conn.execute(
                    """
                    INSERT INTO player_matches
                        (guild_id, match_id, riot_key, riot_id, puuid, agent,
                         team_id, result, team_score, enemy_score, kills, deaths,
                         assists, score, rounds, acs, adr, headshots, bodyshots,
                         legshots, damage_dealt, damage_received, tier,
                         performance_score)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(guild_id, match_id, riot_key) DO UPDATE SET
                        riot_id = excluded.riot_id,
                        puuid = excluded.puuid,
                        agent = excluded.agent,
                        team_id = excluded.team_id,
                        result = excluded.result,
                        team_score = excluded.team_score,
                        enemy_score = excluded.enemy_score,
                        kills = excluded.kills,
                        deaths = excluded.deaths,
                        assists = excluded.assists,
                        score = excluded.score,
                        rounds = excluded.rounds,
                        acs = excluded.acs,
                        adr = excluded.adr,
                        headshots = excluded.headshots,
                        bodyshots = excluded.bodyshots,
                        legshots = excluded.legshots,
                        damage_dealt = excluded.damage_dealt,
                        damage_received = excluded.damage_received,
                        tier = excluded.tier,
                        performance_score = excluded.performance_score
                    """,
                    (
                        guild_id,
                        match.match_id,
                        player.riot_key,
                        player.riot_id,
                        player.puuid,
                        player.agent,
                        player.team_id,
                        player.result,
                        player.team_score,
                        player.enemy_score,
                        player.kills,
                        player.deaths,
                        player.assists,
                        player.total_score,
                        player.rounds,
                        player.acs,
                        player.adr,
                        player.headshots,
                        player.bodyshots,
                        player.legshots,
                        player.damage_dealt,
                        player.damage_received,
                        player.tier,
                        player.performance_score,
                    ),
                )
                if player.puuid and not tracked_player.puuid:
                    self._conn.execute(
                        """
                        UPDATE tracked_players SET puuid = ?
                        WHERE guild_id = ? AND riot_key = ?
                        """,
                        (player.puuid, guild_id, player.riot_key),
                    )
        return len(participants)

    def get_leaderboard(
        self, guild_id: int, days: int, *, now_ts: int | None = None
    ) -> list[LeaderboardRow]:
        if now_ts is None:
            now_ts = int(datetime.now(timezone.utc).timestamp())
        cutoff = now_ts - days * 86400
        rows = self._conn.execute(
            """
            SELECT pm.riot_key,
                   tp.riot_id,
                   tp.discord_user_id,
                   COUNT(*) AS games,
                   SUM(CASE WHEN pm.result = 'Win' THEN 1 ELSE 0 END) AS wins,
                   SUM(pm.kills) AS kills,
                   SUM(pm.deaths) AS deaths,
                   SUM(pm.assists) AS assists,
                   SUM(pm.score) AS total_score,
                   SUM(pm.rounds) AS total_rounds,
                   SUM(pm.headshots) AS headshots,
                   SUM(pm.headshots + pm.bodyshots + pm.legshots) AS shots,
                   SUM(pm.damage_dealt) AS damage,
                   SUM(COALESCE(pm.performance_score, 0)) AS total_performance,
                   COUNT(pm.performance_score) AS performance_games
            FROM player_matches AS pm
            JOIN tracked_players AS tp
              ON tp.guild_id = pm.guild_id AND tp.riot_key = pm.riot_key
            JOIN matches AS m
              ON m.guild_id = pm.guild_id AND m.match_id = pm.match_id
            WHERE pm.guild_id = ? AND m.started_at_ts >= ?
              AND LOWER(m.queue_name) = 'competitive'
            GROUP BY pm.riot_key, tp.riot_id, tp.discord_user_id
            """,
            (guild_id, cutoff),
        ).fetchall()
        leaderboard = [
            LeaderboardRow(
                riot_id=row["riot_id"],
                discord_user_id=row["discord_user_id"],
                games=int(row["games"]),
                wins=int(row["wins"]),
                kills=int(row["kills"]),
                deaths=int(row["deaths"]),
                assists=int(row["assists"]),
                total_score=int(row["total_score"]),
                total_rounds=int(row["total_rounds"]),
                headshots=int(row["headshots"]),
                shots=int(row["shots"]),
                damage=int(row["damage"]),
                total_performance=int(row["total_performance"] or 0),
                performance_games=int(row["performance_games"] or 0),
            )
            for row in rows
        ]
        leaderboard.sort(
            key=lambda row: (
                -(
                    row.average_performance
                    if row.average_performance is not None
                    else -1
                ),
                -(row.acs if row.acs is not None else -1),
                -row.games,
                row.riot_id.casefold(),
            )
        )
        return leaderboard
