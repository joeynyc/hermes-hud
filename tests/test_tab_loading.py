"""Each tab collects only its own data, when viewed; `r` reloads only the visible tab."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

import hermes_hud.hud as hud_mod
from hermes_hud.collectors.cron import CronJob, CronState

TAB_COLLECTORS = {
    "1": ["config", "corrections", "cron", "health", "memory", "projects", "sessions", "skills"],
    "2": ["all"],
    "3": ["cron"],
    "4": ["projects"],
    "5": ["health"],
    "6": ["corrections"],
    "7": ["agents", "cron"],
    "8": ["profiles"],
    "9": ["patterns"],
}


@pytest.fixture
def calls(env_override, monkeypatch):
    """Record which collectors the tabs run."""
    calls = []
    for name in {name for names in TAB_COLLECTORS.values() for name in names}:
        def run(name=name, collect=getattr(hud_mod, f"collect_{name}")):
            calls.append(name)
            return collect()
        monkeypatch.setattr(hud_mod, f"collect_{name}", run)
    monkeypatch.setenv("HERMES_HUD_NOBOOT", "1")
    return calls


@pytest.fixture
def cron_loads(calls, monkeypatch):
    """Make the n-th cron collection return 30 jobs named 'load n', once the gate is open."""
    loads = []
    gate = threading.Event()
    gate.set()

    def collect():
        loads.append(threading.current_thread())
        name = f"load {len(loads)}"
        gate.wait(5)
        return CronState(jobs=[
            CronJob(id=str(i), name=name, prompt="", schedule_display="", enabled=True, state="scheduled")
            for i in range(30)
        ])

    monkeypatch.setattr(hud_mod, "collect_cron", collect)
    yield SimpleNamespace(loads=loads, gate=gate)
    gate.set()


def drive(scenario):
    async def run():
        app = hud_mod.HermesHUD()
        async with app.run_test(size=(100, 30)) as pilot:
            async def press(*keys, settle=True):
                for key in keys:
                    await pilot.press(key)
                    if settle:
                        await app.workers.wait_for_complete()
                        await pilot.pause()
            await app.workers.wait_for_complete()
            await scenario(app, press)
    asyncio.run(run())


def text(app, tab_id):
    return "\n".join(str(w.render()) for w in app.query(f"#{tab_id}-scroll Static"))


async def until(condition):
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(0.01)


def test_each_tab_runs_only_its_own_collectors(calls):
    async def scenario(app, press):
        assert calls == [], "the overview collects its own data at boot"
        for key in "23456789":
            calls.clear()
            await press(key)
            assert sorted(calls) == TAB_COLLECTORS[key]
        calls.clear()
        await press(*"123456789")
        assert calls == [], "going back to a loaded tab must not collect again"

    drive(scenario)


def test_refresh_loads_the_visible_tab_now_and_the_others_when_viewed(calls):
    async def scenario(app, press):
        await press(*"35")
        calls.clear()
        await press("r")
        assert calls == ["health"]
        for key in "31":
            calls.clear()
            await press(key)
            assert sorted(calls) == TAB_COLLECTORS[key]
        calls.clear()
        await press(*"531")
        assert calls == [], "all three are current again"

    drive(scenario)


def test_tab_keeps_its_old_content_until_the_new_data_is_there(cron_loads):
    async def scenario(app, press):
        await press("3", "5", "r")
        cron_loads.gate.clear()
        await press("3", settle=False)
        await until(lambda: len(cron_loads.loads) == 2)
        assert "load 1" in text(app, "cron")
        cron_loads.gate.set()
        await press()
        await until(lambda: "load 2" in text(app, "cron"))
        assert "load 1" not in text(app, "cron")

    drive(scenario)


def test_slow_tab_does_not_hold_up_another(cron_loads):
    async def scenario(app, press):
        cron_loads.gate.clear()
        await press("3", settle=False)
        await until(lambda: cron_loads.loads)
        await press("5", settle=False)
        await until(lambda: "SYSTEM HEALTH" in text(app, "health"))
        assert "AUTONOMOUS JOBS" not in text(app, "cron"), "cron must still be loading"
        cron_loads.gate.set()
        await until(lambda: "load 1" in text(app, "cron"))

    drive(scenario)


def test_refresh_elsewhere_during_a_load_makes_the_tab_load_again_when_viewed(cron_loads):
    async def scenario(app, press):
        cron_loads.gate.clear()
        await press("3", settle=False)
        await until(lambda: cron_loads.loads)
        await press("5", "r", settle=False)
        cron_loads.gate.set()
        await until(lambda: not app._loading)
        assert len(cron_loads.loads) == 1, "nobody is looking at it"
        await press("3")
        assert "load 2" in text(app, "cron")

    drive(scenario)


def test_refresh_keeps_the_scroll_position(cron_loads):
    async def scenario(app, press):
        scroll = app.query_one("#cron-scroll")
        await press("3")
        await until(lambda: scroll.max_scroll_y > 5)
        await press(*"jjjjj")
        assert scroll.scroll_offset.y == 5
        for keys in ("r", "5r3"):
            await press(*keys)
            await until(lambda: scroll.max_scroll_y > 5)
            assert scroll.scroll_offset.y == 5

    drive(scenario)


def test_one_finished_message_per_refresh(cron_loads, monkeypatch):
    async def scenario(app, press):
        messages = []
        monkeypatch.setattr(app, "notify", lambda message, **kwargs: messages.append(message))
        await press("3", "r", "5", "3")
        assert messages == ["Refreshing data...", "Data refreshed!"]

    drive(scenario)
