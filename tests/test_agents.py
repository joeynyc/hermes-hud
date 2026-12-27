"""Tests for live agent collection."""

from __future__ import annotations

import concurrent.futures
import re
import sqlite3
import subprocess
import threading

import pytest

from hermes_hud.collectors import agents as agents_module
from hermes_hud.collectors.agents import AgentProcess
from hermes_hud.collectors.health import _check_process


def test_process_scans_are_bounded_concurrent_and_results_stay_ordered(monkeypatch):
    specs = [("first", "first-bin"), ("second", "second-bin"), ("third", "third-bin")]
    barrier = threading.Barrier(len(specs))
    calls = []
    workers = []

    def fake_executor(*, max_workers):
        workers.append(max_workers)
        return concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)

    def fake_process_info(name, binary):
        calls.append((name, binary))
        barrier.wait(timeout=2)
        if name == "first":
            return [
                AgentProcess(name, binary, running=True, pid=101),
                AgentProcess(name, binary, running=True, pid=9001),
            ]
        if name == "second":
            return [
                AgentProcess(name, binary, running=True, pid=101),
                AgentProcess(name, binary, running=True, pid=9002),
                AgentProcess(name, binary, running=True, pid=202),
            ]
        return [AgentProcess(name, binary, running=False)]

    monkeypatch.setattr(agents_module, "AGENT_PROCESSES", specs)
    monkeypatch.setattr(agents_module, "ThreadPoolExecutor", fake_executor)
    monkeypatch.setattr(agents_module, "_get_process_info", fake_process_info)
    monkeypatch.setattr(agents_module, "_list_tmux_panes", lambda: [])
    monkeypatch.setattr(agents_module, "_get_recent_sessions", lambda hermes_dir: [])
    monkeypatch.setattr(agents_module.os, "getpid", lambda: 9001)
    monkeypatch.setattr(agents_module.os, "getppid", lambda: 9002)

    state = agents_module.collect_agents("/missing")

    assert workers == [4]
    assert sorted(calls) == sorted(specs)
    assert [(agent.name, agent.pid, agent.running) for agent in state.processes] == [
        ("first", 101, True),
        ("second", 202, True),
        ("third", None, False),
    ]


def _recent_sessions(tmp_path, sessions, messages=()):
    conn = sqlite3.connect(tmp_path / "state.db")
    conn.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, title TEXT,"
        " started_at REAL, ended_at REAL, model TEXT)"
    )
    conn.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT, tool_calls TEXT)")
    conn.executemany("INSERT INTO sessions (id, started_at) VALUES (?, ?)", sessions)
    conn.executemany("INSERT INTO messages VALUES (?, ?, ?)", messages)
    conn.commit()
    conn.close()
    return agents_module._get_recent_sessions(str(tmp_path), limit=4)


def test_recent_sessions_break_ties_by_id_at_the_limit(tmp_path):
    sessions = _recent_sessions(
        tmp_path,
        [("e", 100.0), ("c", 100.0), ("old", 50.0), ("d", 100.0), ("new", 200.0), ("b", 100.0)],
        [("m1", "c", None), ("m2", "c", "[]"), ("m3", "c", '[{"id": 1}]'), ("m4", "e", None)],
    )

    assert [(s.session_id, s.message_count, s.tool_call_count) for s in sessions] == [
        ("new", 0, 0),
        ("b", 0, 0),
        ("c", 3, 1),
        ("d", 0, 0),
    ]


def test_recent_sessions_order_iso_then_numeric_then_null(tmp_path):
    sessions = _recent_sessions(
        tmp_path,
        [("null", None), ("numeric", 1.8e9), ("iso-old", "2026-04-01T10:00:00"), ("iso-new", "2026-04-02T10:00:00")],
    )

    assert [s.session_id for s in sessions] == ["iso-new", "iso-old", "numeric", "null"]
    assert sessions[-1].started_at is None


def test_process_scan_fallback_is_preserved(monkeypatch):
    def missing_pgrep(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(agents_module.subprocess, "run", missing_pgrep)

    result = agents_module._get_process_info_linux("missing", "missing-bin")

    assert len(result) == 1
    assert result[0].name == "missing"
    assert result[0].binary == "missing-bin"
    assert result[0].running is False
    assert result[0].pid is None


@pytest.mark.parametrize("service_running", [False, True])
def test_concurrent_pgrep_is_not_mistaken_for_the_service(monkeypatch, service_running):
    def fake_run(args, **kwargs):
        if args[0] != "pgrep":
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="")
        # The process table also holds the same pgrep, started by another check
        processes = {101: " ".join(args)}
        if service_running:
            processes[202] = "/usr/bin/llama-server --port 8080"
        pids = [str(pid) for pid, command in processes.items() if re.search(args[-1], command)]
        return subprocess.CompletedProcess(args, 0 if pids else 1, stdout="\n".join(pids), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    expected = [202] if service_running else [None]
    assert [_check_process("llama-server", "llama-server").pid] == expected
    for scan in (agents_module._get_process_info_linux, agents_module._get_process_info_macos):
        assert [agent.pid for agent in scan("llama-server", "llama-server")] == expected
