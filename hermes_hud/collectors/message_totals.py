"""Remembered totals over the messages table, so a refresh reads only new rows.

While every row already counted is still there, only rows with a higher rowid
are read; otherwise the totals are counted again from the start.

That check cannot see an older row being edited in place, so totals are also
counted again once they are older than MAX_AGE.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from typing import TypeVar

MAX_AGE = 300  # seconds

T = TypeVar("T")

# (add_rows, db path) -> (totals, time of full count, file id, number of rows, last rowid, last row)
_known: dict[tuple, tuple] = {}


def read_totals(add_rows: Callable[[sqlite3.Connection, int, T], T], db_path: str, empty: T) -> T:
    """Return the totals of all messages.

    `add_rows(conn, rowid, totals)` returns `totals` plus the rows after `rowid`.
    It must not change `totals`: other threads may use them, and they stay valid if it fails.
    """
    key = (add_rows, db_path)
    stat = os.stat(db_path)
    file_id = (stat.st_dev, stat.st_ino)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("BEGIN")  # one snapshot for all reads below
        rows, last = conn.execute(
            "SELECT (SELECT COUNT(*) FROM messages), (SELECT COALESCE(MAX(rowid), 0) FROM messages)"
        ).fetchone()

        totals, counted_at, known_last = empty, time.monotonic(), 0
        known = _known.get(key)
        if known and counted_at - known[1] < MAX_AGE and _still_there(conn, file_id, rows, *known[2:]):
            totals, counted_at, _, _, known_last, _ = known
        totals = add_rows(conn, known_last, totals)
        _known[key] = (totals, counted_at, file_id, rows, last, _row(conn, last))
    return totals


def _still_there(conn: sqlite3.Connection, file_id: tuple, rows: int,
                 known_file: tuple, known_rows: int, known_last: int, known_row: tuple | None) -> bool:
    if file_id != known_file or _row(conn, known_last) != known_row:
        return False
    newer = conn.execute("SELECT COUNT(*) FROM messages WHERE rowid > ?", (known_last,)).fetchone()[0]
    return rows - newer == known_rows


def _row(conn: sqlite3.Connection, rowid: int) -> tuple | None:
    return conn.execute("SELECT * FROM messages WHERE rowid = ?", (rowid,)).fetchone()
