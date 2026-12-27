"""Refreshes read only new messages; the result must equal a first read of the same database."""

import json
import os
import shutil
import sqlite3
import threading
import time

import pytest

from hermes_hud.collectors import message_totals
from hermes_hud.collectors.corrections import collect_corrections
from hermes_hud.collectors.patterns import collect_patterns
from hermes_hud.collectors.sessions import collect_sessions


def _calls(*names):
    return json.dumps([{"function": {"name": name}} for name in names])


def _add(conn, sid, timestamp, content=None, tools=None, role=None):
    conn.execute(
        "INSERT INTO messages (session_id, role, content, tool_calls, timestamp) VALUES (?, ?, ?, ?, ?)",
        (sid, role or ("assistant" if tools else "user"), content, _calls(*tools) if tools else None, timestamp),
    )
    conn.commit()


def _make_home(path):
    path.mkdir()
    conn = sqlite3.connect(path / "state.db")
    conn.executescript("""
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY, source TEXT, title TEXT, started_at REAL, ended_at REAL, model TEXT,
            message_count INTEGER DEFAULT 0, tool_call_count INTEGER DEFAULT 0,
            input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0,
            cache_read_tokens INTEGER DEFAULT 0, cache_write_tokens INTEGER DEFAULT 0,
            reasoning_tokens INTEGER DEFAULT 0, estimated_cost_usd REAL DEFAULT 0, model_config TEXT
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id),
            role TEXT NOT NULL, content TEXT, tool_calls TEXT, timestamp REAL NOT NULL
        );
    """)
    for i, sid in enumerate(("a", "b")):
        conn.execute("INSERT INTO sessions (id, source, title, started_at) VALUES (?, 'cli', ?, ?)",
                     (sid, f"title {sid}", 1e9 + i))
        _add(conn, sid, 100, f"that is wrong, says {sid}")
        _add(conn, sid, 101, tools=["read", "patch"])
        _add(conn, sid, 102, tools=["test"])
        _add(conn, sid, 103, f"actually, says {sid}")
    return conn


def _collect(home):
    home = str(home)
    return (
        list(collect_sessions(home).tool_usage.items()),
        repr(collect_corrections(home)),
        repr(collect_patterns(home)),
    )


def _first_read(home, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(message_totals, "_known", {})
        return _collect(home)


@pytest.fixture
def home(tmp_path):
    conn = _make_home(tmp_path / "hermes")
    yield tmp_path / "hermes", conn
    conn.close()


def _append(conn):
    _add(conn, "a", 104, tools=["read", "patch", "test"])
    _add(conn, "b", 105, "not right, and WRONG again")


def _delete_session(conn):
    conn.execute("DELETE FROM messages WHERE session_id = 'a'")
    conn.execute("DELETE FROM sessions WHERE id = 'a'")
    conn.commit()


def _replace_messages(conn):
    """Delete a session's messages and insert as many new ones."""
    conn.execute("DELETE FROM messages WHERE session_id = 'b'")
    _add(conn, "b", 100, "verify it")
    _add(conn, "b", 101, tools=["web"])
    _add(conn, "b", 102, tools=["web", "web"])
    _add(conn, "b", 103, "thanks")


def _compact(conn):
    """Add kept messages again with their old timestamps, older than what is already there."""
    _add(conn, "a", 99, tools=["summary"])
    _add(conn, "a", 101.5, tools=["patch", "read"])
    _add(conn, "a", 50, "that was wrong long ago")


@pytest.mark.parametrize("change", [_append, _delete_session, _replace_messages, _compact])
def test_refresh_after_change_equals_first_read(home, monkeypatch, change):
    path, conn = home
    before = _collect(path)
    change(conn)
    after = _collect(path)
    assert after != before
    assert after == _first_read(path, monkeypatch)


def test_replaced_database_file_is_read_from_the_start(home, tmp_path, monkeypatch):
    path, conn = home
    _collect(path)
    conn.close()
    # Same number of rows and same last row; only an older row differs.
    shutil.copy(path / "state.db", tmp_path / "restored.db")
    restored = sqlite3.connect(tmp_path / "restored.db")
    restored.execute("UPDATE messages SET tool_calls = ? WHERE id = 2", (_calls("other"),))
    restored.commit()
    restored.close()
    os.replace(tmp_path / "restored.db", path / "state.db")
    after = _collect(path)
    assert dict(after[0])["other"] == 1
    assert after == _first_read(path, monkeypatch)


def test_database_restored_in_place_is_read_from_the_start(home, tmp_path, monkeypatch):
    path, conn = home
    backup = sqlite3.connect(tmp_path / "backup.db")
    conn.backup(backup)
    for i in range(3):
        _add(conn, "a", 200 + i, tools=["lost"])
    _collect(path)
    # Back to the backup in the same file, then past the last row that was read.
    backup.backup(conn)
    backup.close()
    for i in range(5):
        _add(conn, "a", 300 + i, tools=["kept"])
    after = _collect(path)
    assert "lost" not in dict(after[0])
    assert after == _first_read(path, monkeypatch)


def test_tool_runs_follow_time_not_insertion_order(home):
    path, conn = home
    _collect(path)
    _add(conn, "a", 101.5, tools=["web"])
    runs = [w.tool_sequence for w in collect_patterns(str(path)).tool_workflows]
    assert ["patch", "web", "test"] in runs
    assert ["patch", "test", "web"] not in runs


def test_newest_three_corrections_win(home):
    path, conn = home
    _collect(path)
    for timestamp in (300, 200, 400, 250):
        _add(conn, "b", timestamp, f"wrong at {timestamp}")
    corrections = repr(collect_corrections(str(path)))
    assert [t for t in (200, 250, 300, 400) if f"wrong at {t}" in corrections] == [250, 300, 400]


def test_failed_read_is_not_kept(home, monkeypatch):
    path, conn = home
    _collect(path)
    _append(conn)
    conn.execute("ALTER TABLE messages RENAME TO away")
    assert collect_sessions(str(path)).tool_usage == {}
    conn.execute("ALTER TABLE away RENAME TO messages")
    assert _collect(path) == _first_read(path, monkeypatch)


def test_refresh_leaves_earlier_result_alone(home):
    path, conn = home
    earlier = collect_sessions(str(path)).tool_usage
    copy = dict(earlier)
    _append(conn)
    assert collect_sessions(str(path)).tool_usage != copy
    assert earlier == copy


def test_edit_of_older_message_shows_within_max_age(home, monkeypatch):
    path, conn = home
    _collect(path)
    conn.execute("UPDATE messages SET tool_calls = ? WHERE id = 2", (_calls("edited"),))
    conn.execute("UPDATE messages SET content = 'push back on that' WHERE id = 1")
    conn.commit()
    now = time.monotonic()
    monkeypatch.setattr(message_totals.time, "monotonic", lambda: now)
    now += message_totals.MAX_AGE - 60
    _append(conn)
    assert "edited" not in dict(_collect(path)[0])  # only the new rows were read
    now += 60  # reading new rows must not extend the age
    after = _collect(path)
    assert dict(after[0])["edited"] == 1
    assert after == _first_read(path, monkeypatch)


def test_first_prompts_are_the_same_without_hermes_index(home):
    path, conn = home
    _add(conn, "a", 50, "deploy docker now")
    _add(conn, "b", 50, "deploy docker now")
    without = repr(collect_patterns(str(path)))
    assert "deploy docker now" in without
    conn.execute("CREATE INDEX idx_messages_session ON messages(session_id, timestamp)")
    assert repr(collect_patterns(str(path))) == without


def test_homes_do_not_mix(home, tmp_path, monkeypatch):
    path, _ = home
    other = _make_home(tmp_path / "other")
    _append(other)
    other.close()
    for _ in range(2):
        for each in (path, tmp_path / "other"):
            assert _collect(each) == _first_read(each, monkeypatch)


def test_parallel_refreshes_count_new_rows_once(home, monkeypatch):
    path, conn = home
    _collect(path)
    _append(conn)
    barrier = threading.Barrier(6)
    results = []

    def refresh():
        barrier.wait()
        results.append(_collect(path))

    threads = [threading.Thread(target=refresh) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [_first_read(path, monkeypatch)] * 6
