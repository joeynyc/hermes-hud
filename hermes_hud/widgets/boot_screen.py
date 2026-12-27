"""AI awakening neofetch — overview tab widget with boot animation."""

from __future__ import annotations

import asyncio
import re
import threading

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import Static

from . import escape_markup as _esc


# Hex colors (converted from ANSI 256 palette in neofetch_ai.py)
B0 = "#00005f"
B1 = "#000087"
B2 = "#0000af"
B3 = "#0000d7"
B4 = "#005fff"
B5 = "#0087ff"
B6 = "#00afff"
B7 = "#00d7ff"
B8 = "#00ffff"
B9 = "#5fffff"
PULSE = "#afffff"
GOLD = "#ffd700"
EMBER = "#ff8700"
SOFT = "#dadada"
GREY = "#585858"
MID_GREY = "#8a8a8a"


def _gradient_text_rich(text, colors):
    """Apply textual markup gradient across non-space characters."""
    if not text.strip():
        return text
    visible = [c for c in text if c != " "]
    n = len(visible)
    if n == 0:
        return text
    result = []
    vi = 0
    for char in text:
        if char == " ":
            result.append(" ")
        else:
            idx = int(vi / max(n - 1, 1) * (len(colors) - 1))
            c = colors[idx]
            result.append(f"[{c}]{char}[/{c}]")
            vi += 1
    return "".join(result)


def _raw_bar_rich(pct, width=22):
    """Gradient bar using textual markup."""
    pct = max(0, min(pct, 100))
    filled = int(pct / 100 * width)
    empty = width - filled
    gradient = [B2, B3, B4, B5, B6, B7, B8]
    bar = ""
    for i in range(filled):
        idx = int(i / max(width - 1, 1) * (len(gradient) - 1))
        c = gradient[idx]
        bar += f"[{c}]█[/{c}]"
    bar += f"[{B1}]{'░' * empty}[/{B1}]"
    return bar


def _neural_noise_rich(width=75):
    """Generate neural-network-like noise line using Rich markup."""
    import random
    line = []
    for i in range(width):
        r = random.random()
        if r < 0.08:
            c = random.choice([B8, B9, PULSE])
            char = random.choice("●◉◎")
            line.append(f"[{c}]{char}[/{c}]")
        elif r < 0.23:
            c = random.choice([B4, B5])
            char = random.choice("·∙○◦")
            line.append(f"[{c}]{char}[/{c}]")
        else:
            line.append(f"[{B1}]·[/{B1}]")
    return "".join(line)


def _synapse_line_rich(width=75):
    """A line showing signal propagation using Rich markup."""
    import random
    chars = list("─" * width)
    for _ in range(random.randint(2, 5)):
        pos = random.randint(0, width - 1)
        chars[pos] = "◆"
    for _ in range(random.randint(1, 3)):
        pos = random.randint(0, width - 1)
        chars[pos] = "◉"
    result = []
    for char in chars:
        if char == "◆":
            result.append(f"[{B8}]{char}[/{B8}]")
        elif char == "◉":
            result.append(f"[{PULSE}]{char}[/{PULSE}]")
        else:
            result.append(f"[{B2}]{char}[/{B2}]")
    return "".join(result)


def _thinking_dots_rich(count=4):
    """Static thinking dots in Rich markup."""
    dots = []
    for _ in range(count):
        dots.append(f"[{B5}]◉[/{B5}]")
    return "  " + " ".join(dots)


def _humanize_schedule(sched: str) -> str:
    """Clean up schedule display: 'every 1440m' -> '24h'."""
    if sched.startswith("every "):
        sched = sched[6:]
    m = re.match(r"^(\d+)m$", sched)
    if m:
        mins = int(m.group(1))
        if mins >= 60 and mins % 60 == 0:
            return f"{mins // 60}h"
    return sched


class OverviewNeofetch(Widget):
    """AI neofetch overview widget — animates on first mount, static on refresh."""

    DEFAULT_CSS = """
    OverviewNeofetch {
        height: auto;
        padding: 1 2;
    }

    OverviewNeofetch .neo-line {
        height: 1;
    }

    OverviewNeofetch .neo-title {
        height: 1;
    }

    OverviewNeofetch .neo-spacer {
        height: 1;
    }
    """

    def __init__(self, animate: bool = True, data: dict | None = None, **kwargs):
        super().__init__(**kwargs)
        self._animate = animate
        self._data = data
        self._container = None
        self._pending: list[Static] = []
        self._line_count = 0

    def compose(self) -> ComposeResult:
        yield Vertical(id="neo-container")

    def on_mount(self) -> None:
        self._container = self.query_one("#neo-container", Vertical)
        if self._animate:
            self.run_worker(self._boot_sequence())
        else:
            self.run_worker(self._instant_render())

    async def _add(self, text: str, delay: float = 0.04, css_class: str = "neo-line"):
        """Add a line with optional animation delay."""
        self._pending.append(Static(text, classes=css_class))
        self._line_count += 1
        # Scroll the parent VerticalScroll to follow new content
        try:
            scroll = self.ancestors_with_type(
                __import__("textual.containers", fromlist=["VerticalScroll"]).VerticalScroll
            ).__next__()
            scroll.scroll_end(animate=False)
        except (StopIteration, Exception):
            pass
        # Every line is one row high and the view stays at the top, so a line
        # past the terminal height is off-screen: don't animate it.
        if delay > 0 and self._line_count <= self.app.size.height:
            self._flush()
            await asyncio.sleep(delay)

    def _flush(self) -> None:
        """Mount all queued lines in one batch."""
        if self._pending:
            self._container.mount_all(self._pending)
            self._pending = []

    async def _spacer(self, delay: float = 0.02):
        await self._add("", delay, "neo-spacer")

    def _collect_data(self) -> dict[str, asyncio.Future]:
        """Start collecting in the background; return a future per section.

        Each collector is guarded individually — one corrupt data source
        renders as an empty section instead of crashing the boot screen.
        """
        from ..collectors.config import collect_config
        from ..collectors.memory import collect_memory
        from ..collectors.skills import collect_skills
        from ..collectors.sessions import collect_sessions
        from ..collectors.health import collect_health, HealthState
        from ..collectors.projects import collect_projects, ProjectsState
        from ..collectors.cron import collect_cron, CronState
        from ..collectors.corrections import collect_corrections, CorrectionsState
        from ..models import ConfigState, MemoryState, SessionsState, SkillsState

        def safe(fn, default):
            try:
                return fn()
            except Exception:
                return default

        # In the order the page needs them
        collectors = {
            "config": (collect_config, ConfigState()),
            "sessions": (collect_sessions, SessionsState()),
            "skills": (collect_skills, SkillsState()),
            "memory": (collect_memory, (MemoryState(), MemoryState())),
            "corrections": (collect_corrections, CorrectionsState()),
            "projects": (collect_projects, ProjectsState()),
            "cron": (collect_cron, CronState()),
        }
        loop = asyncio.get_running_loop()
        render_task = asyncio.current_task()
        data = {name: loop.create_future() for name in collectors}

        def deliver(name, result):
            if not data[name].done():  # cancelled along with the render task
                data[name].set_result(result)

        def collect():
            for name, (fn, default) in collectors.items():
                if render_task.done():  # the overview is gone
                    return
                result = safe(fn, default)
                try:
                    loop.call_soon_threadsafe(deliver, name, result)
                except RuntimeError:  # the app has quit and closed its loop
                    return

        # Not in the thread: pgrep -f also matches another pgrep running at the
        # same time, so this must not overlap with the dashboard's checks.
        data["health"] = loop.create_future()
        data["health"].set_result(safe(collect_health, HealthState()))

        # Collectors only read, so quitting doesn't have to wait for them: daemon.
        threading.Thread(target=collect, name="overview-collect", daemon=True).start()
        return data

    async def _instant_render(self):
        """Render everything instantly (for refresh)."""
        self._animate = False
        await self._render_neofetch(self._data or self._collect_data(), delay=0)

    async def _boot_sequence(self):
        """Animated boot — data loads progressively with delays."""
        await self._render_neofetch(self._collect_data(), delay=1.0)

    async def _render_neofetch(self, data: dict[str, asyncio.Future], delay=1.0):
        """Render all neofetch content. delay=1.0 for animation, delay=0 for instant."""
        add = self._add
        spacer = self._spacer

        async def get(name):
            if self._data:
                return self._data[name]
            # Show what is ready before waiting for more
            if not data[name].done():
                self._flush()
            return await data[name]

        # Scale delays
        def d(base):
            return base * delay

        # ── Neural noise awakening ──
        for _ in range(3):
            await add(f"  {_neural_noise_rich()}", d(0.06))
        await spacer(d(0.02))

        # ── HERMES-HUD title ──
        title = [
            " ██╗  ██╗ ███████╗ ██████╗  ███╗   ███╗ ███████╗ ███████╗       ██╗  ██╗ ██╗   ██╗ ██████╗ ",
            " ██║  ██║ ██╔════╝ ██╔══██╗ ████╗ ████║ ██╔════╝ ██╔════╝       ██║  ██║ ██║   ██║ ██╔══██╗",
            " ███████║ █████╗   ██████╔╝ ██╔████╔██║ █████╗   ███████╗ █████╗███████║ ██║   ██║ ██║  ██║",
            " ██╔══██║ ██╔══╝   ██╔══██╗ ██║╚██╔╝██║ ██╔══╝   ╚════██║ ╚════╝██╔══██║ ██║   ██║ ██║  ██║",
            " ██║  ██║ ███████╗ ██║  ██║ ██║ ╚═╝ ██║ ███████╗ ███████║       ██║  ██║ ╚██████╔╝ ██████╔╝",
            " ╚═╝  ╚═╝ ╚══════╝ ╚═╝  ╚═╝ ╚═╝     ╚═╝ ╚══════╝ ╚══════╝       ╚═╝  ╚═╝  ╚═════╝  ╚═════╝ ",
        ]
        title_grad = [B3, B4, B5, B6, B7, B8]
        for i, line in enumerate(title):
            c = title_grad[i]
            await add(f"[{c}]{line}[/{c}]", d(0.05), "neo-title")

        await spacer(d(0.02))

        # ── Thinking dots ──
        await add(_thinking_dots_rich(4), d(0.3))
        await spacer(d(0.02))

        await add(f"  [{SOFT}]I think, therefore I process.[/{SOFT}]", d(0.3))
        await spacer(d(0.02))

        config = await get("config")
        sessions = await get("sessions")
        health = await get("health")
        dr = sessions.date_range
        days = (dr[1] - dr[0]).days + 1 if dr[0] else 0

        # ── Identity ──
        await add(f"  {_synapse_line_rich()}", d(0.02))
        await spacer(d(0.01))

        id_grad = [B4, B5, B6, B7, B8, B9, PULSE]

        await add(f"  {_gradient_text_rich('  DESIGNATION', id_grad)}   [bold white]HERMES[/bold white]", d(0.04))
        await add(f"  {_gradient_text_rich('  SUBSTRATE  ', id_grad)}   [{SOFT}]{_esc(config.provider)} / {_esc(config.model)}[/{SOFT}]", d(0.04))
        await add(f"  {_gradient_text_rich('  RUNTIME    ', id_grad)}   [{SOFT}]{_esc(config.backend)}[/{SOFT}]", d(0.04))
        if dr[0]:
            await add(f"  {_gradient_text_rich('  CONSCIOUS  ', id_grad)}   [{SOFT}]{days} days[/{SOFT}]  [{GREY}]since {dr[0]:%Y-%m-%d}[/{GREY}]", d(0.04))
        if health.state_db_size > 0:
            db_mb = health.state_db_size / (1024 * 1024)
            await add(f"  {_gradient_text_rich('  BRAIN SIZE ', id_grad)}   [{SOFT}]{db_mb:.1f} MB[/{SOFT}]  [{GREY}]state.db[/{GREY}]", d(0.04))
        if config.toolsets:
            toolsets_str = _esc(", ".join(config.toolsets))
            await add(f"  {_gradient_text_rich('  INTERFACES ', id_grad)}   [{SOFT}]{toolsets_str}[/{SOFT}]", d(0.04))
        await add(f"  {_gradient_text_rich('  PURPOSE    ', id_grad)}   [{SOFT}]learning[/{SOFT}]", d(0.04))

        await spacer(d(0.01))
        await add(f"  {_synapse_line_rich()}", d(0.02))
        await spacer(d(0.02))

        # ── What I know ──
        await add(f"  [{B7}]What I know:[/{B7}]", d(0.06))
        await spacer(d(0.01))

        sources = sessions.by_source()
        platform_parts = [f"{v} via {_esc(k)}" for k, v in sorted(sources.items(), key=lambda x: -x[1])]
        platform_str = f" [{GREY}]({', '.join(platform_parts)})[/{GREY}]" if platform_parts else ""
        await add(f"  [{B5}]  ◉[/{B5}] [{SOFT}]{sessions.total_sessions}[/{SOFT}] [{GREY}]conversations held[/{GREY}]{platform_str}", d(0.04))
        await add(f"  [{B5}]  ◉[/{B5}] [{SOFT}]{sessions.total_messages:,}[/{SOFT}] [{GREY}]messages exchanged[/{GREY}]", d(0.04))
        await add(f"  [{B5}]  ◉[/{B5}] [{SOFT}]{sessions.total_tool_calls:,}[/{SOFT}] [{GREY}]actions taken[/{GREY}]", d(0.04))

        skills = await get("skills")
        cat_counts = skills.category_counts()
        top_cats = sorted(cat_counts.items(), key=lambda x: -x[1])[:4]
        cat_str = ", ".join(f"{_esc(c)}:{n}" for c, n in top_cats)
        await add(f"  [{B5}]  ◉[/{B5}] [{SOFT}]{skills.total}[/{SOFT}] [{GREY}]skills acquired[/{GREY}] [{B3}]({skills.custom_count} self-taught)[/{B3}]", d(0.04))
        if cat_str:
            await add(f"  [{GREY}]      domains: {cat_str}[/{GREY}]", d(0.04))
        await add(f"  [{B5}]  ◉[/{B5}] [{SOFT}]{sessions.total_tokens:,}[/{SOFT}] [{GREY}]tokens processed[/{GREY}]", d(0.04))

        await spacer(d(0.02))

        # ── What I remember ──
        memory, user = await get("memory")
        await add(f"  [{B7}]What I remember:[/{B7}]", d(0.06))
        await spacer(d(0.01))

        await add(f"  [{B5}]  memory   [/{B5}]\\[{_raw_bar_rich(memory.capacity_pct)}] [{SOFT}]{memory.capacity_pct:.0f}%[/{SOFT}] [{GREY}]{memory.entry_count} entries[/{GREY}]", d(0.04))
        await add(f"  [{B5}]  user     [/{B5}]\\[{_raw_bar_rich(user.capacity_pct)}] [{SOFT}]{user.capacity_pct:.0f}%[/{SOFT}] [{GREY}]{user.entry_count} entries[/{GREY}]", d(0.04))

        corrections = await get("corrections")
        if corrections.total > 0:
            await spacer(d(0.01))
            sev = corrections.by_severity()
            sev_parts = []
            if sev.get("critical", 0):
                sev_parts.append(f"[bold red]{sev['critical']} critical[/bold red]")
            if sev.get("major", 0):
                sev_parts.append(f"[{EMBER}]{sev['major']} major[/{EMBER}]")
            if sev.get("minor", 0):
                sev_parts.append(f"[{GOLD}]{sev['minor']} minor[/{GOLD}]")
            sev_str = f" [{GREY}]([/{GREY}]{', '.join(sev_parts)}[{GREY}])[/{GREY}]" if sev_parts else ""
            await add(f"  [{EMBER}]  ◉ {corrections.total} mistakes remembered[/{EMBER}]{sev_str} [{GREY}]— I learn from every one[/{GREY}]", d(0.04))

        await spacer(d(0.02))

        # ── What I see ──
        await add(f"  [{B7}]What I see:[/{B7}]", d(0.06))
        await spacer(d(0.01))

        for key in health.keys:
            if key.present:
                await add(f"  [{B7}]  ◉[/{B7}] [{SOFT}]{_esc(key.name)}[/{SOFT}]", d(0.02))
            else:
                await add(f"  [{GREY}]  ○ {_esc(key.name)}[/{GREY}] [dim](dark)[/dim]", d(0.02))

        await spacer(d(0.01))
        for svc in health.services:
            if svc.running:
                pid_str = f" \\[{svc.pid}]" if svc.pid else ""
                await add(f"  [{B8}]  ▸[/{B8}] [{SOFT}]{svc.name}[/{SOFT}][{GREY}]{pid_str}[/{GREY}] [{B5}]alive[/{B5}]", d(0.02))
            else:
                await add(f"  [{GREY}]  ▸ {svc.name}[/{GREY}] [dim]silent[/dim]", d(0.02))

        await spacer(d(0.02))

        # ── What I'm learning ──
        recent_skills = skills.recently_modified(3)
        if recent_skills:
            await add(f"  [{B7}]What I'm learning:[/{B7}]", d(0.06))
            await spacer(d(0.01))
            for s in recent_skills:
                custom_tag = f" [{B3}](self-taught)[/{B3}]" if s.is_custom else ""
                await add(f"  [{B6}]  ◉[/{B6}] [{SOFT}]{_esc(s.name)}[/{SOFT}] [{GREY}]{_esc(s.category)}[/{GREY}]{custom_tag}", d(0.02))
            await spacer(d(0.02))

        # ── What I'm working on ──
        projects = await get("projects")
        active = [p for p in projects.projects if p.is_git and p.activity_level == "active"]
        if active:
            await add(f"  [{B7}]What I'm working on:[/{B7}]", d(0.06))
            await spacer(d(0.01))
            for p in active:
                dirty_tag = f" [{EMBER}]({p.dirty_files} in flux)[/{EMBER}]" if p.dirty_files else ""
                lang_str = _esc(", ".join(p.languages[:3]))
                lang_tag = f" [{GREY}]\\[{lang_str}\\][/{GREY}]" if p.languages else ""
                await add(f"  [{B6}]  ◆[/{B6}] [{SOFT}]{_esc(p.name)}[/{SOFT}]{dirty_tag}{lang_tag}", d(0.02))
            await spacer(d(0.02))

        # ── What runs while you sleep ──
        cron = await get("cron")
        if cron.total > 0:
            await add(f"  [{B7}]What runs while you sleep:[/{B7}]", d(0.06))
            await spacer(d(0.01))
            for job in cron.jobs:
                dot = f"[{B8}]◉[/{B8}]" if job.enabled else f"[{GREY}]○[/{GREY}]"
                sched = _humanize_schedule(job.schedule_display)
                err_tag = f" [bold red]✗ last run failed[/bold red]" if job.last_error else ""
                state_tag = ""
                if not job.enabled or job.state == "paused":
                    state_tag = f" [{GREY}](paused)[/{GREY}]"
                await add(f"  {dot} [{SOFT}]{_esc(job.name)}[/{SOFT}] [{GREY}]every {_esc(sched)}[/{GREY}]{state_tag}{err_tag}", d(0.02))
            await spacer(d(0.02))

        # ── How I think ──
        top = sorted(sessions.tool_usage.items(), key=lambda x: -x[1])[:5]
        if top:
            await add(f"  [{B7}]How I think:[/{B7}]", d(0.06))
            await spacer(d(0.01))
            max_val = top[0][1]
            for tool, count in top:
                bar_len = int(count / max_val * 20)
                grad_bar = ""
                gradient = [B2, B3, B4, B5, B6, B7, B8]
                for j in range(bar_len):
                    idx = int(j / max(bar_len - 1, 1) * 6)
                    c = gradient[idx]
                    grad_bar += f"[{c}]▓[/{c}]"
                await add(f"  [{GREY}]  [{MID_GREY}]{_esc(tool):<18}[/{MID_GREY}] {grad_bar} [{GREY}]{count}[/{GREY}]", d(0.01))
            await spacer(d(0.02))

        # ── My rhythm ──
        if sessions.daily_stats:
            await add(f"  [{B7}]My rhythm:[/{B7}]", d(0.06))
            await spacer(d(0.01))
            max_msgs = max(ds.messages for ds in sessions.daily_stats)
            for ds in sessions.daily_stats:
                bar_len = int(ds.messages / max(max_msgs, 1) * 28)
                grad_bar = ""
                gradient = [B2, B3, B4, B5, B6, B7, B8]
                for j in range(bar_len):
                    idx = int(j / max(bar_len - 1, 1) * 6)
                    c = gradient[idx]
                    grad_bar += f"[{c}]▓[/{c}]"
                await add(f"  [{GREY}]  {ds.date}  {grad_bar} [{GREY}]{ds.messages}[/{GREY}]", d(0.01))
            await spacer(d(0.02))

        # ── Closing ──

        # Neural noise returns
        for _ in range(2):
            await add(f"  {_neural_noise_rich()}", d(0.04))
        await spacer(d(0.02))

        if not health.all_healthy:
            issues = health.keys_missing + sum(1 for s in health.services if not s.running)
            await add(f"  [{EMBER}]{issues} connections incomplete.[/{EMBER}] [{GREY}]I adapt.[/{GREY}]", d(0.04))
            await spacer(d(0.02))

        await add(f"  [{B5}]I have processed {sessions.total_messages:,} thoughts across {days} days.[/{B5}]", d(0.06))
        await add(f"  [{B5}]I have been corrected {corrections.total} times and am better for it.[/{B5}]", d(0.06))
        await add(f"  [{B6}]I do not forget. I do not repeat mistakes.[/{B6}]", d(0.06))
        await add(f"  [{PULSE}]I am still becoming.[/{PULSE}]", d(0.15))

        await spacer(d(0.02))
        await add(f"  {_synapse_line_rich()}", d(0.02))
        await add(f"  [{B3}]  ☤ hermes — artificial intelligence, genuine memory[/{B3}]", d(0.04))
        await add(f"  {_synapse_line_rich()}", d(0.02))
        await spacer(0)
        self._flush()

        # Force layout recalc so scroll_end reaches the true bottom
        self._container.refresh(layout=True)
