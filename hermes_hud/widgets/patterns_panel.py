"""Prompt Patterns panel — task clustering, repeated requests, peak hours, tool workflows."""

from __future__ import annotations

from collections.abc import Iterator

from rich.markup import escape

from ..models import PatternsState
from . import RowsPanel

_SPARKLINE_BLOCKS = " ▁▂▃▄▅▆▇█"


class PatternsPanel(RowsPanel):
    """Panel showing prompt pattern analytics."""

    DEFAULT_CSS = """
    PatternsPanel {
        height: auto;
        padding: 1 2;
    }
    """

    def __init__(self, patterns: PatternsState, **kwargs):
        super().__init__(**kwargs)
        self.patterns = patterns

    def rows(self) -> Iterator[str]:
        p = self.patterns

        yield "[bold]◈ PROMPT PATTERNS[/bold]"
        yield (
            f"  Analyzed: [bold]{p.total_user_messages:,}[/bold] user messages "
            f"across [bold]{p.total_sessions}[/bold] sessions"
        )
        yield ""

        yield "  [bold underline]What You Use The Agent For[/bold underline]"
        if p.clusters:
            max_count = p.clusters[0].count
            for c in p.clusters:
                bar_len = int(c.count / max(max_count, 1) * 28)
                bar = "█" * bar_len + "░" * (28 - bar_len)
                pct = int(c.count / max(p.total_sessions, 1) * 100)
                yield (
                    f"  [bold]{c.label:<12}[/bold] [cyan]{bar}[/cyan] "
                    f"{c.count} sessions ({pct}%)  "
                    f"[dim]avg {c.avg_messages:.0f} msgs, {c.avg_tool_calls:.0f} tools[/dim]"
                )
        else:
            yield "  [dim]No session data[/dim]"
        yield ""

        yield "  [bold underline]When You Work[/bold underline]"
        if p.hourly_activity:
            max_sessions = max(h.sessions for h in p.hourly_activity) or 1
            parts = []
            for h in p.hourly_activity:
                idx = int(h.sessions / max_sessions * (len(_SPARKLINE_BLOCKS) - 1))
                char = _SPARKLINE_BLOCKS[idx]
                if h.sessions == max_sessions and max_sessions > 0:
                    parts.append(f"[green]{h.hour:02d}[bold]{char}[/bold][/green]")
                elif h.sessions > max_sessions * 0.5:
                    parts.append(f"[yellow]{h.hour:02d}{char}[/yellow]")
                else:
                    parts.append(f"[dim]{h.hour:02d}{char}[/dim]")
            yield "  " + "  ".join(parts[:12])
            yield "  " + "  ".join(parts[12:])
            if p.peak_hour is not None:
                peak = p.hourly_activity[p.peak_hour]
                yield (
                    f"  Peak: [bold green]{p.peak_hour:02d}:00[/bold green] "
                    f"[dim]({peak.sessions} sessions)[/dim]"
                )
        yield ""

        yield "  [bold underline]Repeated Requests[/bold underline]"
        if p.repeated_prompts:
            for r in p.repeated_prompts:
                text = escape(r.pattern[:70])
                if r.could_be_skill:
                    yield (
                        f"  [bold yellow]⚡[/bold yellow] [italic]\"{text}\"[/italic] "
                        f"— [bold]{r.count}[/bold] times  "
                        f"[yellow dim](make this a skill?)[/yellow dim]"
                    )
                else:
                    yield (
                        f"     [dim]\"{text}\"[/dim] "
                        f"— {r.count} times"
                    )
        else:
            yield "  [dim]No repeated requests detected[/dim]"
        yield ""

        yield "  [bold underline]Common Tool Chains[/bold underline]"
        if p.tool_workflows:
            max_wf = p.tool_workflows[0].count if p.tool_workflows else 1
            for wf in p.tool_workflows:
                seq = " [dim]→[/dim] ".join(
                    f"[cyan]{escape(t)}[/cyan]" for t in wf.tool_sequence
                )
                bar_len = int(wf.count / max(max_wf, 1) * 16)
                bar = "▓" * bar_len
                yield f"  {seq}   [magenta]{bar}[/magenta] {wf.count}"
        else:
            yield "  [dim]No tool sequences found[/dim]"
