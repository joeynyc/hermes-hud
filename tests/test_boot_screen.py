"""Overview boot: data arrives from threads while the page is being rendered."""

import asyncio
import importlib
import random
import threading
import time
from types import SimpleNamespace

import pytest

from hermes_hud.collectors import health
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
    gate.passed = threading.Event()

    def held(collect):
        def wrapper():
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


def test_quit_does_not_wait_for_data(no_boot, gate):
    async def run():
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, lambda: _shows(app, "I think, therefore I process."))
            await pilot.press("q")
        assert not app.is_running
        assert not gate.passed.is_set(), "quit waited for the collector"
        gate.set()  # asyncio.run() joins the collector threads

    asyncio.run(run())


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


def test_lines_do_not_depend_on_the_order_data_arrives(no_boot, monkeypatch):
    # Real processes may come and go between the two renders
    monkeypatch.setattr(health, "_check_process", lambda name, _: health.ServiceStatus(name))
    expected = asyncio.run(_final_lines())

    # Data for the bottom of the page arrives first, data for the top last.
    done = {name: threading.Event() for name in COLLECTORS}
    arrived = []

    def after(name, previous):
        def make(collect):
            def wrapper():
                assert previous is None or done[previous].wait(10)
                result = collect()
                arrived.append(name)
                done[name].set()
                return result
            return wrapper
        return make

    _wrap_collector(monkeypatch, "cron", after("cron", None))
    _wrap_collector(monkeypatch, "corrections", after("corrections", "cron"))
    _wrap_collector(monkeypatch, "sessions", after("sessions", "corrections"))

    assert asyncio.run(_final_lines()) == expected
    assert arrived == ["cron", "corrections", "sessions"]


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

    monkeypatch.setattr(boot_screen, "asyncio", SimpleNamespace(
        sleep=sleep,
        create_task=asyncio.create_task,
        get_running_loop=asyncio.get_running_loop,
    ))

    async def run():
        app = HermesHUD()
        async with app.run_test(size=(120, 40)) as pilot:
            await _until(pilot, lambda: len(pauses) == 5)
            await pilot.resize_terminal(120, 12)
            resized.set()
            await _until(pilot, lambda: _shows(app, LAST_LINE))
            assert len(pauses) == 12 < len(_lines(app))

    asyncio.run(run())
