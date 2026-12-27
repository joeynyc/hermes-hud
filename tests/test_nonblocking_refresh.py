"""Loading data must not block the UI, and must never show stale data."""

import asyncio
import threading
from pathlib import Path

import pytest

import hermes_hud.hud as hud_mod
from hermes_hud.collectors.health import HealthState, ServiceStatus
from hermes_hud.collectors.projects import ProjectInfo, ProjectsState, collect_projects
from hermes_hud.widgets.boot_screen import OverviewNeofetch


class GatedProjects:
    """A projects collector that blocks until released, returning self.name as read at its start."""

    def __init__(self):
        self.name = "first"
        self.calls = 0
        self.finished = 0
        self.started = threading.Event()
        self.gate = threading.Event()

    def __call__(self):
        self.calls += 1
        state = ProjectsState(projects=[ProjectInfo(name="p", path="/p")], projects_dir=self.name)
        self.started.set()
        # The timeout only matters if a load blocks the event loop again.
        self.gate.wait(timeout=5)
        self.finished += 1
        return state


@pytest.fixture
def projects(env_override, monkeypatch):
    collector = GatedProjects()
    monkeypatch.setattr(hud_mod, "collect_projects", collector)
    monkeypatch.setenv("HERMES_HUD_NOBOOT", "1")
    yield collector
    collector.gate.set()


async def _settle(app, pilot):
    await app.workers.wait_for_complete()
    await pilot.pause()
    await app.workers.wait_for_complete()  # the overview rebuilt by a refresh
    await pilot.pause()


def _text(app, tab):
    return "\n".join(
        str(w.render()) for w in app.query(f"#{tab}-scroll Static")
        if not w.has_class("status-line")
    )


def test_ui_responds_during_load(projects):
    async def run():
        app = hud_mod.HermesHUD()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("4")
            assert await asyncio.to_thread(projects.started.wait, 5)
            await pilot.press("2", "ctrl+p")
            assert projects.finished == 0, "load must still be running"
            assert app.query_one("#tabs").active == "tab-dashboard"
            assert len(app.screen_stack) == 2, "command palette must open"

            projects.gate.set()
            await _settle(app, pilot)
            assert "first" in _text(app, "projects")  # applied below the palette

    asyncio.run(run())


def test_refreshes_during_load_merge_into_one_with_fresh_data(projects):
    async def run():
        app = hud_mod.HermesHUD()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("4")
            assert await asyncio.to_thread(projects.started.wait, 5)
            projects.name = "second"  # changed after the running load read it
            await pilot.press("r", "r", "r")
            projects.gate.set()
            await _settle(app, pilot)

            assert projects.calls == 2
            assert "second" in _text(app, "projects")
            assert "first" not in _text(app, "projects")
            assert len(app.query(OverviewNeofetch)) == 1

    asyncio.run(run())


def test_quit_does_not_wait_for_a_running_load(projects):
    async def run():
        app = hud_mod.HermesHUD()
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("4")
            assert await asyncio.to_thread(projects.started.wait, 5)
            await pilot.press("q")

    asyncio.run(run())  # closing the event loop must not wait either
    assert projects.finished == 0


def test_failing_collector_warns_and_leaves_an_empty_panel(projects, monkeypatch):
    def boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(hud_mod, "collect_cron", boom)
    projects.gate.set()

    async def run():
        app = hud_mod.HermesHUD()
        warnings = []
        notify = app.notify
        monkeypatch.setattr(app, "notify", lambda message, **kwargs: (
            warnings.append(message) if kwargs.get("severity") == "warning" else notify(message, **kwargs)
        ))
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("3")
            await _settle(app, pilot)
            assert warnings == ["cron data unavailable (RuntimeError)"]
            assert "No cron jobs" in _text(app, "cron")
            await pilot.press("4")
            await _settle(app, pilot)
            assert "first" in _text(app, "projects")

    asyncio.run(run())


@pytest.mark.parametrize("broken", [None, "memory", "sessions"])
def test_refreshed_overview_matches_the_boot_overview(projects, env_override, monkeypatch, broken):
    """The overview keeps its content, also when a data source is broken."""
    monkeypatch.setattr(hud_mod, "collect_projects", collect_projects)
    # Real health data depends on the processes running on this machine.
    health = HealthState(services=[ServiceStatus(name="gateway", running=True, pid=1)])
    monkeypatch.setattr(hud_mod, "collect_health", lambda: health)
    monkeypatch.setattr("hermes_hud.collectors.health.collect_health", lambda: health)
    # The overview measures memory against the default limits, not the configured ones.
    config = Path(env_override["hermes_home"]) / "config.yaml"
    config.write_text(config.read_text().replace("memory_char_limit: 2200", "memory_char_limit: 300"))
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr("random.choice", lambda options: options[0])
    monkeypatch.setattr("random.randint", lambda low, high: low)
    if broken:
        def boom():
            raise RuntimeError("boom")
        monkeypatch.setattr(hud_mod, f"collect_{broken}", boom)
        monkeypatch.setattr(f"hermes_hud.collectors.{broken}.collect_{broken}", boom)

    async def run():
        app = hud_mod.HermesHUD()
        async with app.run_test(size=(100, 30)) as pilot:
            await _settle(app, pilot)
            before = _text(app, "overview")
            old = app.query_one(OverviewNeofetch)
            await pilot.press("r")
            await _settle(app, pilot)
            assert app.query_one(OverviewNeofetch) is not old
            assert "still becoming" in before
            assert _text(app, "overview") == before

    asyncio.run(run())
