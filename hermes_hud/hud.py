#!/usr/bin/env python3
"""Hermes Self-Improvement HUD — Terminal UI."""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Callable
from concurrent.futures import Future
from datetime import datetime
from functools import partial

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import Footer, Header, Static, TabbedContent, TabPane

from .cli import main
from .collect import collect_all
from .collectors.config import collect_config
from .collectors.memory import collect_memory
from .collectors.sessions import collect_sessions
from .collectors.skills import collect_skills
from .collectors.cron import collect_cron, CronState
from .collectors.projects import collect_projects, ProjectsState
from .collectors.health import collect_health, HealthState
from .collectors.corrections import collect_corrections, CorrectionsState
from .models import (
    ConfigState, HUDState, MemoryState, PatternsState, ProfilesState, SessionsState, SkillsState,
)
from .widgets.overview import OverviewPanel
from .widgets.memory_panel import MemoryPanel
from .widgets.skills_panel import SkillsPanel
from .widgets.sessions_panel import SessionsPanel
from .widgets.timeline_panel import TimelinePanel
from .widgets.diff_panel import DiffPanel
from .widgets.cron_panel import CronPanel
from .widgets.projects_panel import ProjectsPanel
from .widgets.health_panel import HealthPanel
from .widgets.corrections_panel import CorrectionsPanel
from .widgets.agents_panel import AgentsPanel
from .collectors.agents import collect_agents, AgentsState
from .collectors.profiles import collect_profiles
from .collectors.patterns import collect_patterns
from .widgets.boot_screen import OverviewNeofetch
from .widgets.profiles_panel import ProfilesPanel
from .widgets.patterns_panel import PatternsPanel


# ── Theme palettes (derived from neofetch variants) ──

HERMES_THEMES = [
    Theme(
        name="hermes-ai",
        primary="#00afff",      # bright blue
        secondary="#0087ff",    # deeper blue
        warning="#ffd700",      # gold
        error="#ff8700",        # ember
        success="#00ffff",      # cyan
        accent="#afffff",       # electric white-blue
        foreground="#dadada",   # soft white
        background="#0a0a12",   # near-black with blue cast
        surface="#0e1020",      # dark blue-black
        panel="#141830",        # slightly lighter panel
        boost="#1c2040",        # hover/focus
        dark=True,
        luminosity_spread=0.15,
        text_alpha=0.95,
        variables={"button-color-foreground": "#0a0a12"},
    ),
    Theme(
        name="hermes-blade-runner",
        primary="#ffaf00",      # amber
        secondary="#d78700",    # dark amber
        warning="#ff8700",      # orange
        error="#ff0087",        # neon pink
        success="#00afff",      # neon blue
        accent="#ffd7af",       # warm white
        foreground="#ffd7af",   # warm white
        background="#0a0800",   # near-black with amber cast
        surface="#141008",      # dark amber-black
        panel="#1c1810",        # slightly lighter
        boost="#242018",        # hover/focus
        dark=True,
        luminosity_spread=0.15,
        text_alpha=0.95,
        variables={"button-color-foreground": "#0a0800"},
    ),
    Theme(
        name="hermes-fsociety",
        primary="#00af00",      # terminal green
        secondary="#008700",    # dull green
        warning="#ffff00",      # yellow
        error="#d70000",        # blood red
        success="#00ff00",      # hacker green
        accent="#00ff00",       # hacker green
        foreground="#c0c0c0",   # light grey
        background="#000000",   # pure black
        surface="#080808",      # near-black
        panel="#101010",        # dark grey
        boost="#181818",        # hover/focus
        dark=True,
        luminosity_spread=0.1,
        text_alpha=0.95,
        variables={"button-color-foreground": "#000000"},
    ),
    Theme(
        name="hermes-anime",
        primary="#af5fff",      # purple
        secondary="#875fff",    # hair purple
        warning="#ffafd7",      # soft pink
        error="#ff0087",        # hot pink
        success="#00ffff",      # neon cyan
        accent="#d7afff",       # lilac
        foreground="#dadada",   # soft white
        background="#0a0010",   # near-black with purple cast
        surface="#100820",      # dark purple-black
        panel="#181030",        # slightly lighter
        boost="#201840",        # hover/focus
        dark=True,
        luminosity_spread=0.15,
        text_alpha=0.95,
        variables={"button-color-foreground": "#0a0010"},
    ),
]

DEFAULT_THEME = "hermes-ai"


TAB_DEFS = [
    # (id, label, key)
    ("overview",    "☤ Overview",    "1"),
    ("dashboard",   "◎ Dashboard",   "2"),
    ("cron",        "⏱ Cron Jobs",   "3"),
    ("projects",    "◆ Projects",    "4"),
    ("health",      "⚿ Health",      "5"),
    ("corrections", "✦ Corrections", "6"),
    ("agents",      "⚡ Agents",     "7"),
    ("profiles",    "▣ Profiles",    "8"),
    ("patterns",    "◈ Patterns",    "9"),
]


def _start(collect) -> Future:
    """Run a collector in a daemon thread, so quitting does not wait for it."""
    future = Future()
    future.set_running_or_notify_cancel()  # from here on it cannot be cancelled

    def run():
        try:
            future.set_result(collect())
        except BaseException as exc:
            future.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()
    return future


class HermesHUD(App):
    """Hermes Self-Improvement HUD."""

    TITLE = "☤ Hermes HUD"
    SUB_TITLE = "Consciousness Monitor"

    CSS = """
    Screen {
        background: $surface;
    }

    VerticalScroll {
        scrollbar-size: 1 1;
    }

    TabbedContent {
        height: 1fr;
    }

    TabPane {
        padding: 0;
    }

    OverviewPanel {
        margin: 1 2;
        border: solid $primary;
    }

    DiffPanel {
        margin: 0 2 1 2;
        border: solid $secondary;
    }

    MemoryPanel {
        margin: 0 2 1 2;
        border: solid $error;
    }

    SkillsPanel {
        margin: 0 2 1 2;
        border: solid $success;
    }

    SessionsPanel {
        margin: 0 2 1 2;
        border: solid $warning;
    }

    TimelinePanel {
        margin: 0 2 1 2;
        border: solid $accent;
    }

    CronPanel {
        margin: 1 2;
        border: solid $success;
    }

    ProjectsPanel {
        margin: 1 2;
        border: solid $warning;
    }

    HealthPanel {
        margin: 1 2;
        border: solid $primary;
    }

    CorrectionsPanel {
        margin: 1 2;
        border: solid $error;
    }

    AgentsPanel {
        margin: 1 2;
        border: solid $accent;
    }

    ProfilesPanel {
        margin: 1 2;
        border: solid $secondary;
    }

    PatternsPanel {
        margin: 1 2;
        border: solid $warning;
    }

    .status-line {
        margin: 0 2 1 2;
        height: auto;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit", priority=True),
        Binding("r", "refresh", "Refresh", priority=True),
        *[Binding(td[2], f"switch_tab('{td[0]}')", td[1], show=False) for td in TAB_DEFS],
        Binding("j", "scroll_down", "Scroll Down", show=False),
        Binding("k", "scroll_up", "Scroll Up", show=False),
        Binding("g", "scroll_home", "Top", show=False),
        Binding("G", "scroll_end", "Bottom", show=False),
        Binding("pageup", "page_up", "Page Up", show=False),
        Binding("pagedown", "page_down", "Page Down", show=False),
        Binding("space", "page_down", "Page Down", show=False, key_display="Space"),
        Binding("n", "page_down", "Next Page", show=False),
        Binding("b", "page_up", "Previous Page", show=False),
    ]

    def __init__(self):
        super().__init__()
        # Tabs to load when next viewed. The overview loads itself at boot.
        self._stale = {tab_id for tab_id, _label, _key in TAB_DEFS} - {"overview"}
        self._loading: set[str] = set()
        self._refreshing = False
        for theme in HERMES_THEMES:
            self.register_theme(theme)
        self.theme = DEFAULT_THEME

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="tabs"):
            for tab_id, label, _key in TAB_DEFS:
                with TabPane(label, id=f"tab-{tab_id}"):
                    yield VerticalScroll(id=f"{tab_id}-scroll")
        yield Footer()

    def on_mount(self) -> None:
        """Boot the overview neofetch, then lazy-load other tabs on switch."""
        animate = not os.environ.get("HERMES_HUD_NOBOOT")
        overview_scroll = self.query_one("#overview-scroll", VerticalScroll)
        overview_scroll.mount(OverviewNeofetch(animate=animate))

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        """Load a tab when it is first viewed, or first viewed after a refresh."""
        self._load_visible_tab()

    def _status_line(self) -> Static:
        """Create the common status line widget."""
        return Static(
            f"  [dim]Last refreshed: {datetime.now():%H:%M:%S} │ "
            f"[bold]r[/bold] refresh │ [bold]q[/bold] quit │ "
            f"[bold]1-8[/bold] switch tabs │ [bold]j/k[/bold] line scroll │ [bold]Space/b/n[/bold] page scroll[/dim]",
            classes="status-line",
        )

    def _populate_tab(self, tab_id: str, widgets: list[Widget]) -> None:
        """Clear and mount widgets into a tab's scroll container."""
        scroll = self.query_one(f"#{tab_id}-scroll", VerticalScroll)
        scroll.remove_children()
        for w in widgets:
            scroll.mount(w)
        if tab_id != "overview":
            scroll.mount(self._status_line())

    def _collect_safe(self, future, default, label: str):
        """Unwrap a collector future, falling back to an empty default on failure.

        One corrupt data source must not take down the whole dashboard —
        the affected panel renders empty instead.
        """
        try:
            return future.result()
        except Exception as exc:
            self.notify(
                f"{label} data unavailable ({type(exc).__name__})",
                severity="warning",
            )
            return default

    def _load_visible_tab(self) -> None:
        """Load the visible tab in the background, unless it is up to date."""
        tab_id = self._active_tab()
        if tab_id in self._stale and tab_id not in self._loading:
            self._loading.add(tab_id)
            self.run_worker(partial(self._load_tab, tab_id))

    async def _load_tab(self, tab_id: str) -> None:
        """Collect a tab's data off the event loop, then rebuild the tab.

        Each tab has at most one load running. A refresh during a load marks
        the tab stale again, so it loads once more, however many there were.
        """
        while tab_id in self._stale and tab_id == self._active_tab():
            self._stale.remove(tab_id)
            sources, build = self._tab_content(tab_id)
            futures = {label: _start(collect) for label, (collect, _empty) in sources.items()}
            await asyncio.gather(*map(asyncio.wrap_future, futures.values()), return_exceptions=True)
            self._populate_tab(tab_id, build({
                label: self._collect_safe(futures[label], empty, label)
                for label, (_collect, empty) in sources.items()
            }))
            if self._refreshing and tab_id not in self._stale:
                self._refreshing = False
                self.notify("Data refreshed!", severity="information")
        self._loading.remove(tab_id)

    def _tab_content(self, tab_id: str) -> tuple[dict[str, tuple], Callable[[dict], list[Widget]]]:
        """Return what a tab collects and how to build its widgets from that.

        The first item maps a label to (collector, result to use if it fails),
        the second takes the results by label.
        """
        match tab_id:
            case "overview":
                return {
                    "config": (collect_config, ConfigState()),
                    "memory": (collect_memory, (MemoryState(), MemoryState())),
                    "skills": (collect_skills, SkillsState()),
                    "sessions": (collect_sessions, SessionsState()),
                    "health": (collect_health, HealthState()),
                    "projects": (collect_projects, ProjectsState()),
                    "cron": (collect_cron, CronState()),
                    "corrections": (collect_corrections, CorrectionsState()),
                }, lambda data: [OverviewNeofetch(animate=False, data=data)]
            case "dashboard":
                return {"dashboard": (collect_all, HUDState())}, lambda data: [
                    OverviewPanel(data["dashboard"]),
                    DiffPanel(),
                    MemoryPanel(data["dashboard"].memory, data["dashboard"].user),
                    SkillsPanel(data["dashboard"].skills),
                    SessionsPanel(data["dashboard"].sessions),
                    TimelinePanel(data["dashboard"].timeline),
                ]
            case "cron":
                return {"cron": (collect_cron, CronState())}, lambda data: [CronPanel(data["cron"])]
            case "projects":
                return {"projects": (collect_projects, ProjectsState())}, lambda data: [
                    ProjectsPanel(data["projects"])]
            case "health":
                return {"health": (collect_health, HealthState())}, lambda data: [
                    HealthPanel(data["health"])]
            case "corrections":
                return {"corrections": (collect_corrections, CorrectionsState())}, lambda data: [
                    CorrectionsPanel(data["corrections"])]
            case "agents":
                return {
                    "agents": (collect_agents, AgentsState()),
                    "cron": (collect_cron, CronState()),
                }, lambda data: [AgentsPanel(data["agents"], data["cron"])]
            case "profiles":
                return {"profiles": (collect_profiles, ProfilesState())}, lambda data: [
                    ProfilesPanel(data["profiles"])]
            case "patterns":
                return {"patterns": (collect_patterns, PatternsState())}, lambda data: [
                    PatternsPanel(data["patterns"])]
        raise ValueError(f"unknown tab: {tab_id}")

    def action_refresh(self) -> None:
        """Reload the visible tab; the others reload when next viewed."""
        self.notify("Refreshing data...")
        self._refreshing = True
        self._stale.update(tab_id for tab_id, _label, _key in TAB_DEFS)
        self._load_visible_tab()

    def action_switch_tab(self, tab_id: str) -> None:
        """Switch to a tab by its ID."""
        self.query_one("#tabs", TabbedContent).active = f"tab-{tab_id}"

    def _active_tab(self) -> str:
        """Return the ID of the visible tab."""
        return self.query_one("#tabs", TabbedContent).active.removeprefix("tab-")

    def _active_scroll(self) -> VerticalScroll:
        """Return the scroll container for the active tab."""
        return self.query_one(f"#{self._active_tab()}-scroll", VerticalScroll)

    def action_scroll_down(self) -> None:
        self._active_scroll().scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self._active_scroll().scroll_up(animate=False)

    def action_scroll_home(self) -> None:
        self._active_scroll().scroll_home(animate=False)

    def action_scroll_end(self) -> None:
        self._active_scroll().scroll_end(animate=False)

    def action_page_up(self) -> None:
        self._active_scroll().scroll_page_up(animate=False)

    def action_page_down(self) -> None:
        self._active_scroll().scroll_page_down(animate=False)


if __name__ == "__main__":
    main()
