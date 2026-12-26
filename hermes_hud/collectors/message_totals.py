"""Running totals over the messages table, so a refresh reads only new rows.

Hermes adds and deletes messages, but never rewrites their text or tool calls
and never reuses a rowid. While every row already counted is still there, only
newer rows need reading; otherwise the totals are rebuilt from the start.

An older row edited in place by some other tool keeps its old counts until the next rebuild.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import closing

CORRECTION_WORDS = ("wrong", "incorrect", "verify", "actually", "not right", "not correct", "not true", "push back")


def _tool_names(tool_calls: str) -> Iterator[str | None]:
    """Yield the tool name of each call, None where it has no name."""
    try:
        calls = json.loads(tool_calls)
        if isinstance(calls, list):
            for call in calls:
                name = call.get("function", {}).get("name")
                yield sys.intern(name) if isinstance(name, str) else None
    except Exception:
        return


class ToolCalls:
    """Calls per tool, and the most common runs of three tools within a session."""

    def __init__(self):
        self._usage: dict[str, int] = {}
        self._workflows: list[tuple[tuple, int]] = []
        self._sequences: dict[str, list[str]] = {}
        self._newest: dict[str, float] = {}

    def add_rows_after(self, conn: sqlite3.Connection, rowid: int) -> None:
        usage, sequences, newest = self._usage, self._sequences, self._newest
        out_of_order = set()
        for sid, timestamp, tool_calls in conn.execute("""
            SELECT session_id, timestamp, tool_calls FROM messages
            WHERE rowid > ? AND tool_calls IS NOT NULL AND tool_calls != ''
            ORDER BY rowid
        """, (rowid,)):
            if timestamp < newest.get(sid, timestamp):
                out_of_order.add(sid)
            else:
                newest[sid] = timestamp
            sequence = sequences.setdefault(sid, [])
            for name in _tool_names(tool_calls):
                key = "unknown" if name is None else name
                usage[key] = usage.get(key, 0) + 1
                if name:
                    sequence.append(name)

        # Compaction re-adds messages with their old timestamps.
        for sid in out_of_order:
            sequences[sid] = [name for (tool_calls,) in conn.execute("""
                SELECT tool_calls FROM messages
                WHERE session_id = ? AND tool_calls IS NOT NULL AND tool_calls != ''
                ORDER BY timestamp, rowid
            """, (sid,)) for name in _tool_names(tool_calls) if name]

        runs: Counter = Counter()
        for sid in sorted(sequences):
            sequence = sequences[sid]
            runs.update(zip(sequence, sequence[1:], sequence[2:]))
        self._workflows = runs.most_common(10)

    def result(self) -> tuple[dict[str, int], list[tuple[tuple, int]]]:
        """Return (calls per tool, ten most common runs with their count)."""
        return dict(self._usage), self._workflows


class UserMessages:
    """Number of user messages, and the newest three containing each correction word."""

    def __init__(self):
        self._count = 0
        self._matches: list[int] = []

    def add_rows_after(self, conn: sqlite3.Connection, rowid: int) -> None:
        self._count += conn.execute(
            "SELECT COUNT(*) FROM messages WHERE rowid > ? AND role = 'user'", (rowid,)
        ).fetchone()[0]
        self._matches = [row[0] for row in conn.execute(f"""
            SELECT DISTINCT rowid FROM (
                SELECT m.rowid, ROW_NUMBER() OVER (
                    PARTITION BY words.column1 ORDER BY m.timestamp DESC, m.rowid
                ) AS newest
                FROM messages m
                CROSS JOIN (VALUES {', '.join('(?)' for _ in CORRECTION_WORDS)}) words
                CROSS JOIN sessions s
                WHERE (m.rowid > ? OR m.rowid IN (SELECT value FROM json_each(?)))
                AND m.role = 'user'
                AND m.content LIKE '%' || words.column1 || '%'
                AND s.id = m.session_id
            ) WHERE newest <= 3
        """, (*CORRECTION_WORDS, rowid, json.dumps(self._matches)))]

    def result(self) -> tuple[int, list[int]]:
        """Return (number of user messages, rowids of the matches)."""
        return self._count, self._matches


# Collectors run in parallel: the first one reads, the others wait and use its totals.
_locks = {ToolCalls: threading.Lock(), UserMessages: threading.Lock()}
# (kind, db path) -> (file id, last rowid, last row, number of rows, totals)
_known: dict[tuple, tuple] = {}


def read_totals(kind: type, db_path: str):
    """Return the result of `kind`, brought up to date with the database."""
    key = (kind, db_path)
    with _locks[kind]:
        stat = os.stat(db_path)
        file_id = (stat.st_dev, stat.st_ino)
        with closing(sqlite3.connect(db_path)) as conn:
            conn.execute("BEGIN")  # one snapshot for all reads below
            rows, last = conn.execute(
                "SELECT (SELECT COUNT(*) FROM messages), (SELECT MAX(rowid) FROM messages)"
            ).fetchone()
            last = last or 0

            # Taken out until the read succeeds: a failed read must not leave half-added totals.
            known_file, known_last, known_row, known_rows, totals = _known.pop(key, (None, 0, None, 0, None))
            if (file_id != known_file or _row(conn, known_last) != known_row
                    or rows - _rows_after(conn, known_last) != known_rows):
                totals, known_last = kind(), 0
            if last > known_last:
                totals.add_rows_after(conn, known_last)
            _known[key] = (file_id, last, _row(conn, last), rows, totals)
            return totals.result()


def _rows_after(conn: sqlite3.Connection, rowid: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM messages WHERE rowid > ?", (rowid,)).fetchone()[0]


def _row(conn: sqlite3.Connection, rowid: int) -> tuple | None:
    return conn.execute("SELECT session_id, timestamp, role, content FROM messages WHERE rowid = ?", (rowid,)).fetchone()
