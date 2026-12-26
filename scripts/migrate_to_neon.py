"""Copy data from the local SQLite file to the Postgres database in DATABASE_URL.

Run from the bot folder after `neon init` has put DATABASE_URL in `.env`:

    python scripts/migrate_to_neon.py [path/to/valorant_tracker.db]

Existing rows in Postgres are kept (ON CONFLICT DO NOTHING), so it is safe to
run the script more than once.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from valorant_bot.config import load_settings
from valorant_bot.database import Database

TABLES = (
    "guild_config",
    "tracked_players",
    "processed_matches",
    "matches",
    "player_matches",
)


def main() -> int:
    settings = load_settings()
    if not settings.database_url:
        print("DATABASE_URL is not set. Run `neon init` first.")
        return 1
    source_path = Path(sys.argv[1]) if len(sys.argv) > 1 else settings.database_path
    if not source_path.exists():
        print(f"SQLite file not found: {source_path}")
        return 1

    source = sqlite3.connect(str(source_path))
    source.row_factory = sqlite3.Row
    target = Database(url=settings.database_url)
    try:
        for table in TABLES:
            columns = [
                row["name"]
                for row in source.execute(f"PRAGMA table_info({table})").fetchall()
            ]
            if not columns:
                print(f"{table}: missing in SQLite file, skipped")
                continue
            rows = source.execute(
                f"SELECT {', '.join(columns)} FROM {table}"
            ).fetchall()
            placeholders = ", ".join("?" for _ in columns)
            sql = (
                f"INSERT INTO {table} ({', '.join(columns)}) "
                f"VALUES ({placeholders}) ON CONFLICT DO NOTHING"
            )
            with target._conn:
                for row in rows:
                    target._conn.execute(sql, [row[column] for column in columns])
            print(f"{table}: {len(rows)} row(s) copied")
        with target._conn:
            target._conn.execute(
                """
                SELECT setval(
                    pg_get_serial_sequence('tracked_players', 'id'),
                    COALESCE((SELECT MAX(id) FROM tracked_players), 1),
                    (SELECT COUNT(*) > 0 FROM tracked_players)
                )
                """
            )
    finally:
        source.close()
        target.close()
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
