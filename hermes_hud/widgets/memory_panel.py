"""Memory panel — shows all memory entries color-coded by type."""

from __future__ import annotations

from collections.abc import Iterator

from rich.markup import escape

from ..models import MemoryState
from . import RowsPanel

# Category styling
CATEGORY_STYLES = {
    "correction": ("red bold", "✦"),
    "environment": ("cyan", "⚙"),
    "preference": ("green", "♦"),
    "project": ("yellow", "◆"),
    "todo": ("magenta", "☐"),
    "other": ("dim", "·"),
}


class MemoryPanel(RowsPanel):
    """Panel showing memory entries categorized and color-coded."""

    DEFAULT_CSS = """
    MemoryPanel {
        height: auto;
        padding: 1 2;
        border: solid $secondary;
    }
    """

    def __init__(self, memory: MemoryState, user: MemoryState, **kwargs):
        super().__init__(**kwargs)
        self.memory = memory
        self.user = user

    def rows(self) -> Iterator[str]:
        yield "[bold]◎ MEMORY & LEARNING[/bold]"
        yield ""

        # Summary
        mem_cats = self.memory.count_by_category()
        usr_cats = self.user.count_by_category()
        corrections = mem_cats.get("correction", 0) + usr_cats.get("correction", 0)
        yield (
            f"  {self.memory.entry_count + self.user.entry_count} total entries │ "
            f"[red bold]{corrections} corrections absorbed[/red bold]"
        )
        yield ""

        # Memory entries
        yield ("  [bold underline]Agent Memory[/bold underline] "
               f"[dim]({self.memory.capacity_pct:.0f}% capacity)[/dim]")
        yield from self._render_entries(self.memory.entries)

        yield ""

        # User profile entries
        yield ("  [bold underline]User Profile[/bold underline] "
               f"[dim]({self.user.capacity_pct:.0f}% capacity)[/dim]")
        yield from self._render_entries(self.user.entries)

        yield ""

        # Legend
        legend_parts = []
        for cat, (style, icon) in CATEGORY_STYLES.items():
            legend_parts.append(f"[{style}]{icon} {cat}[/{style}]")
        yield "  " + "  ".join(legend_parts)

    @staticmethod
    def _render_entries(entries):
        for entry in entries:
            style, icon = CATEGORY_STYLES.get(entry.category, ("dim", "·"))
            text = escape(entry.text.replace("\n", " "))
            if len(text) > 100:
                text = text[:97] + "..."
            yield f"  [{style}]{icon} {text}[/{style}]"
