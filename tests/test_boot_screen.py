"""Overview boot: data arrives from a thread while the page is being rendered."""

import asyncio
import importlib
import random
import threading
import time
from types import SimpleNamespace

import pytest

from hermes_hud.hud import HermesHUD
from hermes_hud.widgets import boot_screen
from hermes_hud.widgets.boot_screen import OverviewNeofetch

COLLECTORS = [
    "config", "memory", "skills", "sessions",
    "health", "projects", "cron", "corrections",
]
LAST_LINE = "genuine memory"


def _wrap_collector(monkeypatch, name, make_wrapper):
    """Replace a collector for the overview only (hud.py holds its own reference)."""
    module = importlib.import_module(f"hermes_hud.collectors.{name}")
    attr = f"collect_{name}"
    monkeypatch.setattr(module, attr, make_wrapper(getattr(module, attr)))


@pytest.fixture
def no_boot(env_override, monkeypatch):
    monkeypatch.setenv("HERMES_HUD_NOBOOT", "1")


@pytest.fixture
def gate(monkeypatch):
    """Hold the overview's session collector until the gate is set."""
    gate = threading.Event()
    gate.reached = threading.Event()
    gate.passed = threading.Event()

    def held(collect):
        def wrapper():
            gate.reached.set()
            gate.wait(10)
            gate.passed.set()
            return collect()
        return wrapper

    _wrap_collector(monkeypatch, "sessions", held)
    yield gate
    gate.set()


def _lines(app):
    return [
        (sorted(line.classes), str(line.render()))
        for line in app.query("#neo-container Static")
    ]


def _shows(app, text):
    return any(text in line for _, line in _lines(app))


def _collector_thread():
    return next(t for t in threading.enumerate() if t.name == "overview-collect")


def _patch_sleep(monkeypatch, sleep):
    monkeypatch.setattr(boot_screen, "asyncio", SimpleNamespace(
        sleep=sleep,
        current_task=asyncio.current_task,
        get_running_loop=asyncio.get_running_loop,
    ))


async def _until(pilot, condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "condition not reached"
        await pilot.pause(0.01)


async def _final_lines():
    random.seed(7)  # the noise lines are random
    app = HermesHUD()
    async with app.run_test(size=(120, 40)) as pilot:
        await _until(pilot, lambda: _shows(app, LAST_LINE))
        return _lines(app)


def test_header_shows_and_keys_work_while_data_is_loading(no_boot, gate):
    async def run():
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, lambda: _shows(app, "I think, therefore I process."))
            assert not _shows(app, "conversations held")

            await pilot.press("2")
            await pilot.press("1")
            assert app.query_one("#tabs").active == "tab-overview"

            gate.set()
            await _until(pilot, lambda: _shows(app, LAST_LINE))
            assert _shows(app, "conversations held")

    asyncio.run(run())


def test_quit_does_not_wait_for_data(no_boot, gate, monkeypatch):
    thread_errors = []
    monkeypatch.setattr(threading, "excepthook", thread_errors.append)

    async def run():
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, gate.reached.is_set)
            await pilot.press("q")
        assert not app.is_running

    asyncio.run(run())
    assert not gate.passed.is_set(), "quit waited for the collector"
    thread = _collector_thread()
    assert thread.daemon, "the process would wait for the collector"

    # The collector finishes after the app's event loop is gone
    gate.set()
    thread.join(10)
    assert thread_errors == []


def test_quit_between_two_lines(env_override, monkeypatch):
    monkeypatch.delenv("HERMES_HUD_NOBOOT", raising=False)

    async def run():
        app = HermesHUD()
        pauses = []

        async def sleep(delay):
            pauses.append(delay)
            if len(pauses) == 5:
                app.exit()

        _patch_sleep(monkeypatch, sleep)
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, lambda: not app.is_running)

    asyncio.run(run())


def test_removed_overview_stops_collecting(no_boot, gate, monkeypatch):
    started = []
    for name in COLLECTORS:
        _wrap_collector(monkeypatch, name, lambda collect, name=name: (
            lambda: (started.append(name), collect())[1]
        ))

    loop_errors = []

    async def run():
        asyncio.get_running_loop().set_exception_handler(
            lambda loop, context: loop_errors.append(context)
        )
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, gate.reached.is_set)
            thread = _collector_thread()
            await app.query_one(OverviewNeofetch).remove()
            gate.set()
            await _until(pilot, lambda: not thread.is_alive())
            await pilot.pause()  # let the late result arrive

    asyncio.run(run())
    assert sorted(started) == ["config", "health", "sessions"]
    assert loop_errors == []


def test_refresh_while_data_is_loading_leaves_one_complete_overview(no_boot, gate):
    async def run():
        random.seed(7)
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, lambda: _shows(app, "I think, therefore I process."))
            await pilot.press("r")
            gate.set()
            await _until(pilot, lambda: _shows(app, LAST_LINE))
            assert len(app.query(OverviewNeofetch)) == 1
            text = [line for _, line in _lines(app)]
            assert sum("conversations held" in line for line in text) == 1

    asyncio.run(run())


def test_health_check_does_not_overlap_with_the_dashboard(no_boot, monkeypatch):
    """pgrep -f matches a concurrent pgrep, which would report a dead service as alive.

    The dashboard collects synchronously on the event loop, so running there too
    is what keeps the two apart.
    """
    threads = []

    def record(collect):
        def wrapper():
            threads.append(threading.current_thread())
            return collect()
        return wrapper

    _wrap_collector(monkeypatch, "health", record)
    asyncio.run(_final_lines())
    assert threads == [threading.main_thread()]


@pytest.mark.parametrize("broken", [["sessions"], COLLECTORS])
def test_failing_collectors_leave_the_rest_of_the_page(no_boot, monkeypatch, broken):
    def boom(_collect):
        def wrapper():
            raise RuntimeError("boom")
        return wrapper

    for name in broken:
        _wrap_collector(monkeypatch, name, boom)

    text = "\n".join(line for _, line in asyncio.run(_final_lines()))
    assert "0 conversations held" in text
    assert "SUBSTRATE" in text
    assert "I am still becoming." in text
    assert ("What runs while you sleep:" in text) == ("cron" not in broken)


def test_only_lines_that_fit_the_current_terminal_are_animated(env_override, monkeypatch):
    monkeypatch.delenv("HERMES_HUD_NOBOOT", raising=False)
    pauses = []
    resized = asyncio.Event()

    async def sleep(delay):
        pauses.append(delay)
        if len(pauses) == 5:
            await resized.wait()

    _patch_sleep(monkeypatch, sleep)

    async def run():
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, lambda: len(pauses) == 5)
            await pilot.resize_terminal(120, 12)
            resized.set()
            await _until(pilot, lambda: _shows(app, LAST_LINE))
            assert len(pauses) == 12 < len(_lines(app))

    asyncio.run(run())
