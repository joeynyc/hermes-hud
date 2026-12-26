"""Projects panel — shows all projects and their git status."""

from __future__ import annotations

from collections.abc import Iterator

from ..collectors.projects import ProjectInfo, ProjectsState
from . import RowsPanel, escape_markup as _esc


ACTIVITY_STYLES = {
    "active": ("green bold", "▶"),
    "recent": ("yellow", "◆"),
    "stale": ("dim", "◇"),
    "unknown": ("dim", "·"),
    "no git": ("dim italic", "─"),
}


class ProjectsPanel(RowsPanel):
    """Panel showing all projects and their status."""

    DEFAULT_CSS = """
    ProjectsPanel {
        height: auto;
        padding: 1 2;
    }
    """

    def __init__(self, projects: ProjectsState, **kwargs):
        super().__init__(**kwargs)
        self.projects = projects

    def rows(self) -> Iterator[str]:
        yield "[bold]◆ PROJECTS[/bold]"
        yield ""

        ps = self.projects

        # Summary
        yield (
            f"  [bold]{ps.total}[/bold] projects │ "
            f"[bold]{ps.git_repos}[/bold] git repos │ "
            f"[green bold]{ps.active_count} active[/green bold] │ "
            f"[yellow]{ps.dirty_count} dirty[/yellow]"
        )
        yield f"  [dim]{ps.projects_dir}[/dim]"
        yield ""

        # Projects sorted by activity
        sorted_projects = ps.sorted_by_recent()

        # Active projects first with full detail
        active = [p for p in sorted_projects if p.is_git and p.activity_level == "active"]
        recent = [p for p in sorted_projects if p.is_git and p.activity_level == "recent"]
        stale = [p for p in sorted_projects if p.is_git and p.activity_level == "stale"]
        no_git = [p for p in sorted_projects if not p.is_git]

        if active:
            yield "  [green bold]▶ ACTIVE[/green bold]"
            for p in active:
                yield from self._render_project(p, "green")
            yield ""

        if recent:
            yield "  [yellow]◆ RECENT[/yellow]"
            for p in recent:
                yield from self._render_project(p, "yellow")
            yield ""

        if stale:
            yield "  [dim]◇ STALE[/dim]"
            for p in stale:
                yield from self._render_project_compact(p)
            yield ""

        if no_git:
            yield "  [dim]─ NO GIT[/dim]"
            for p in no_git:
                langs = f" \\[{', '.join(p.languages)}]" if p.languages else ""
                mod = f" (modified {p.last_modified:%b %d})" if p.last_modified else ""
                yield f"    [dim]{_esc(p.name)}{langs}{mod}[/dim]"

    def _render_project(self, p: ProjectInfo, color: str) -> Iterator[str]:
        """Render a project with full detail."""
        # Name + branch + status
        dirty_tag = f" [red]({p.dirty_files} dirty)[/red]" if p.dirty_files > 0 else " [green](clean)[/green]"
        langs = f" [dim]{_esc(', '.join(p.languages))}[/dim]" if p.languages else ""

        yield (
            f"    [{color} bold]{_esc(p.name)}[/{color} bold]"
            f"  [dim]({_esc(p.branch)})[/dim]{dirty_tag}{langs}"
        )

        # Last commit
        if p.last_commit_msg:
            msg = p.last_commit_msg[:70]
            if len(p.last_commit_msg) > 70:
                msg += "..."
            yield (
                f"      [dim]{p.last_commit_ago} │[/dim] {_esc(msg)}"
            )

        # Stats
        markers = []
        if p.total_commits:
            markers.append(f"{p.total_commits} commits")
        if p.has_readme:
            markers.append("README")
        if p.has_package_json:
            markers.append("npm")
        if p.has_requirements or p.has_pyproject:
            markers.append("pip")
        if markers:
            yield f"      [dim]{' │ '.join(markers)}[/dim]"

    def _render_project_compact(self, p: ProjectInfo) -> Iterator[str]:
        """Render a stale project in compact form."""
        dirty_tag = f" [red]({p.dirty_files} dirty)[/red]" if p.dirty_files > 0 else ""
        ago = f" — {p.last_commit_ago}" if p.last_commit_ago else ""

        yield (
            f"    [dim]{_esc(p.name)} ({_esc(p.branch)}){dirty_tag}{ago}[/dim]"
        )
