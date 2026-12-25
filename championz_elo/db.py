"""SQLite persistence for Championz Elo Monitor."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import tz
from .client import GuildSnapshot


SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    captured_at_local TEXT NOT NULL,
    local_date TEXT NOT NULL,
    local_hour TEXT NOT NULL,
    guild TEXT NOT NULL,
    member_count INTEGER NOT NULL,
    total_elo INTEGER NOT NULL,
    total_item_points INTEGER NOT NULL,
    source_url TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_local_date ON snapshots(local_date, captured_at_local);
CREATE INDEX IF NOT EXISTS idx_snapshots_captured_at ON snapshots(captured_at);

CREATE TABLE IF NOT EXISTS member_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    character TEXT NOT NULL,
    level INTEGER,
    item_points INTEGER,
    elo INTEGER,
    grant_name TEXT NOT NULL DEFAULT '',
    race TEXT NOT NULL DEFAULT '',
    UNIQUE(snapshot_id, character)
);

CREATE INDEX IF NOT EXISTS idx_member_snapshots_snapshot ON member_snapshots(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_member_snapshots_character ON member_snapshots(character);
"""


@dataclass
class SnapshotRow:
    id: int
    captured_at: str
    captured_at_local: str
    local_date: str
    local_hour: str
    guild: str
    member_count: int
    total_elo: int
    total_item_points: int
    source_url: str

    @classmethod
    def from_db(cls, row: sqlite3.Row) -> "SnapshotRow":
        return cls(**{k: row[k] for k in cls.__dataclass_fields__})


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def insert_snapshot(
    conn: sqlite3.Connection,
    snapshot: GuildSnapshot,
    now: datetime | None = None,
) -> tuple[int, SnapshotRow | None]:
    """Insert a new snapshot and return (new_id, previous_snapshot_row)."""
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_local = tz.to_local(now_utc)

    prev_row = conn.execute(
        "SELECT * FROM snapshots ORDER BY captured_at DESC, id DESC LIMIT 1"
    ).fetchone()

    cur = conn.execute(
        """
        INSERT INTO snapshots (
            captured_at, captured_at_local, local_date, local_hour, guild,
            member_count, total_elo, total_item_points, source_url
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_utc.isoformat(timespec="seconds"),
            now_local.isoformat(timespec="seconds"),
            now_local.strftime("%Y-%m-%d"),
            now_local.strftime("%H:00"),
            snapshot.guild,
            snapshot.member_count,
            snapshot.total_elo,
            snapshot.total_item_points,
            snapshot.url,
        ),
    )
    snapshot_id = int(cur.lastrowid)

    conn.executemany(
        """
        INSERT INTO member_snapshots (
            snapshot_id, character, level, item_points, elo, grant_name, race
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                snapshot_id,
                member.character,
                member.level,
                member.item_points,
                member.elo,
                member.grant_name,
                member.race,
            )
            for member in snapshot.members
        ],
    )
    conn.commit()

    return snapshot_id, SnapshotRow.from_db(prev_row) if prev_row else None


def get_members(conn: sqlite3.Connection, snapshot_id: int) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM member_snapshots WHERE snapshot_id = ?",
        (snapshot_id,),
    ).fetchall()
    return {row["character"]: dict(row) for row in rows}


def list_snapshots(conn: sqlite3.Connection, where: str = "", params: tuple[Any, ...] = ()) -> list[SnapshotRow]:
    sql = "SELECT * FROM snapshots"
    if where:
        sql += f" WHERE {where}"
    sql += " ORDER BY captured_at ASC, id ASC"
    return [SnapshotRow.from_db(row) for row in conn.execute(sql, params).fetchall()]


def latest_snapshot(conn: sqlite3.Connection, before_date: str | None = None) -> SnapshotRow | None:
    if before_date:
        row = conn.execute(
            "SELECT * FROM snapshots WHERE local_date < ? ORDER BY captured_at DESC, id DESC LIMIT 1",
            (before_date,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM snapshots ORDER BY captured_at DESC, id DESC LIMIT 1"
        ).fetchone()
    return SnapshotRow.from_db(row) if row else None
