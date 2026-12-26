#!/usr/bin/env python3
"""Hermes Self-Improvement HUD — Terminal UI."""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import Future, ThreadPoolExecutor

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.theme import Theme
from textual.widgets import Footer, Header, Static, TabbedContent, TabPane

from .collect import collect_all
from .collectors.memory import collect_memory
from .collectors.cron import collect_cron, CronState
from .collectors.projects import collect_projects, ProjectsState
from .collectors.health import collect_health, HealthState
from .collectors.corrections import collect_corrections, CorrectionsState
from .models import HUDState, PatternsState, ProfilesState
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
    ]

    def __init__(self):
        super().__init__()
        self.state: HUDState | None = None
        self._booted = False
        self._load_lock = asyncio.Lock()
        self._latest_load = 0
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
        self._booted = False

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        """Lazy-load tab data when first switching away from overview."""
        if not self._booted and event.pane.id != "tab-overview":
            self._booted = True
            self.run_worker(self._load_data())

    def _status_line(self) -> Static:
        """Create the common status line widget."""
        return Static(
            f"  [dim]Last refreshed: {self.state.collected_at:%H:%M:%S} │ "
            f"[bold]r[/bold] refresh │ [bold]q[/bold] quit │ "
            f"[bold]1-8[/bold] switch tabs │ [bold]j/k[/bold] scroll[/dim]",
            classes="status-line",
        )

    def _populate_tab(self, tab_id: str, widgets: list) -> None:
        """Clear and mount widgets into a tab's scroll container."""
        scroll = self.query_one(f"#{tab_id}-scroll", VerticalScroll)
        scroll.remove_children()
        for w in widgets:
            scroll.mount(w)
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

    async def _load_data(self, refresh_overview: bool = False) -> None:
        """Collect all data off the event loop, then rebuild the dashboard tabs.

        Loads run one at a time. A request that is still waiting when a newer
        one arrives is dropped: the newer one collects fresher data.
        """
        self._latest_load += 1
        load = self._latest_load
        async with self._load_lock:
            if load == self._latest_load:
                self._show_data(await asyncio.to_thread(self._collect), refresh_overview)

    @staticmethod
    def _collect() -> list[Future]:
        """Run all collectors in parallel and wait for them to finish."""
        with ThreadPoolExecutor(max_workers=8) as pool:
            return [pool.submit(collect) for collect in (
                collect_all,
                collect_memory,
                collect_cron,
                collect_projects,
                collect_health,
                collect_corrections,
                collect_agents,
                collect_profiles,
                collect_patterns,
            )]

    def _show_data(self, futures: list[Future], refresh_overview: bool) -> None:
        """Rebuild the dashboard tabs, and the overview on refresh."""
        (f_state, f_memory, f_cron, f_projects, f_health, f_corrections,
         f_agents, f_profiles, f_patterns) = futures

        self.state = self._collect_safe(f_state, HUDState(), "dashboard")
        cron = self._collect_safe(f_cron, CronState(), "cron")
        projects = self._collect_safe(f_projects, ProjectsState(), "projects")
        health = self._collect_safe(f_health, HealthState(), "health")
        corrections = self._collect_safe(f_corrections, CorrectionsState(), "corrections")
        agents = self._collect_safe(f_agents, AgentsState(), "agents")
        profiles = self._collect_safe(f_profiles, ProfilesState(), "profiles")
        patterns = self._collect_safe(f_patterns, PatternsState(), "patterns")

        self._populate_tab("dashboard", [
            OverviewPanel(self.state),
            DiffPanel(),
            MemoryPanel(self.state.memory, self.state.user),
            SkillsPanel(self.state.skills),
            SessionsPanel(self.state.sessions),
            TimelinePanel(self.state.timeline),
        ])
        self._populate_tab("cron", [CronPanel(cron)])
        self._populate_tab("projects", [ProjectsPanel(projects)])
        self._populate_tab("health", [HealthPanel(health)])
        self._populate_tab("corrections", [CorrectionsPanel(corrections)])
        self._populate_tab("agents", [AgentsPanel(agents, cron)])
        self._populate_tab("profiles", [ProfilesPanel(profiles)])
        self._populate_tab("patterns", [PatternsPanel(patterns)])

        if refresh_overview:
            data = None  # without dashboard data the overview collects its own
            if not (f_state.exception() or f_memory.exception()):
                # f_memory, not self.state: the overview uses the default memory limits
                data = (
                    self.state.config, *f_memory.result(), self.state.skills,
                    self.state.sessions, health, projects, cron, corrections,
                )
            overview_scroll = self.query_one("#overview-scroll", VerticalScroll)
            overview_scroll.remove_children()
            overview_scroll.mount(OverviewNeofetch(animate=False, data=data))
            self.notify("Data refreshed!", severity="information")

    def action_refresh(self) -> None:
        """Reload all data including overview."""
        self.notify("Refreshing data...")
        self._booted = True
        self.run_worker(self._load_data(refresh_overview=True))

    def action_switch_tab(self, tab_id: str) -> None:
        """Switch to a tab by its ID."""
        self.query_one("#tabs", TabbedContent).active = f"tab-{tab_id}"

    def _active_scroll(self) -> VerticalScroll:
        """Return the scroll container for the active tab."""
        tabs = self.query_one("#tabs", TabbedContent)
        scroll_id = f"#{tabs.active.removeprefix('tab-')}-scroll"
        return self.query_one(scroll_id, VerticalScroll)

    def action_scroll_down(self) -> None:
        self._active_scroll().scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self._active_scroll().scroll_up(animate=False)

    def action_scroll_home(self) -> None:
        self._active_scroll().scroll_home(animate=False)

    def action_scroll_end(self) -> None:
        self._active_scroll().scroll_end(animate=False)


def _check_hermes_data():
    """Check if Hermes data directory exists. Print helpful message if not."""
    from .collectors.utils import default_hermes_dir
    hermes_dir = default_hermes_dir()
    if not os.path.isdir(hermes_dir):
        print(f"No Hermes data found at {hermes_dir}")
        print()
        print("Hermes HUD reads from your agent's data directory to build the dashboard.")
        print("Without it, panels will be empty.")
        print()
        print("Options:")
        print(f"  1. Install and run Hermes first — data will appear at {hermes_dir}")
        print("  2. Set HERMES_HOME to point to an existing agent data directory:")
        print("     export HERMES_HOME=/path/to/your/.hermes")
        print()
        # Don't exit — let the TUI run anyway (panels will just be empty)


def main():
    """Entry point."""
    import sys

    if "--help" in sys.argv or "-h" in sys.argv:
        print("Usage: hermes-hud [OPTIONS]")
        print()
        print("  Interactive TUI dashboard for Hermes AI agent introspection.")
        print()
        print("Options:")
        print("  --text        Text summary to stdout (no TUI)")
        print("  --snapshot    Save a snapshot for diff tracking")
        print("  --neofetch    AI awakening neofetch (default theme)")
        print("  --ai          Alias for --neofetch")
        print("  --br          Blade Runner neofetch")
        print("  --fsociety    Mr. Robot / fsociety neofetch")
        print("  --anime       Mewtwo ASCII art neofetch")
        print("  -h, --help    Show this message")
        print()
        print("Environment:")
        print("  HERMES_HOME              Agent data directory (default: ~/.hermes)")
        print("  HERMES_HUD_PROJECTS_DIR  Projects scan directory (default: ~/projects)")
        print("  HERMES_HUD_NOBOOT        Skip boot animation in TUI")
        return

    if "--text" in sys.argv:
        from .collect import collect_all, print_summary
        print_summary(collect_all())
        return

    if "--snapshot" in sys.argv:
        from .snapshot import main as snapshot_main
        snapshot_main()
        return

    neofetch_map = {
        "--neofetch": "neofetch_ai",
        "--ai": "neofetch_ai",
        "--br": "neofetch_br",
        "--fsociety": "neofetch_fsociety",
        "--anime": "neofetch_anime",
    }
    for flag, module_name in neofetch_map.items():
        if flag in sys.argv:
            import importlib
            mod = importlib.import_module(f".{module_name}", package="hermes_hud")
            mod.main()
            return

    _check_hermes_data()
    app = HermesHUD()
    app.run()


if __name__ == "__main__":
    main()
