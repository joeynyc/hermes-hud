"""Hermes HUD widgets."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import groupby

from textual import events
from textual.app import ComposeResult
from textual.widgets import Static

# Shared capacity bar color thresholds used across overview, profiles, and boot screen
CAPACITY_RED_PCT = 90
CAPACITY_YELLOW_PCT = 70


def escape_markup(text) -> str:
    """Escape [ in user data so Textual never interprets it as markup."""
    return str(text).replace("[", "\\[")


class RowBlock(Static):
    """Rows of a panel, joined by newlines."""

    def on_click(self, event: events.Click) -> None:
        """Select the double-clicked row; Textual would select the whole block."""
        # Textual 1.x has no text selection.
        if event.chain != 2 or not hasattr(self, "text_select_all"):
            return
        from textual.geometry import Offset
        from textual.selection import Selection

        _, offset = self.screen.get_widget_and_offset_at(event.screen_x, event.screen_y)
        if offset is not None:
            event.prevent_default()
            row_end = len(self.render().plain)  # past the end of any row
            self.screen.selections = {
                self: Selection(Offset(0, offset.y), Offset(row_end, offset.y))
            }

    def get_selection(self, selection) -> tuple[str, str]:
        """Return the selected text; older Textual versions leave out the last row."""
        start, end = selection
        rows = self.render().plain.split("\n")
        if end is not None:
            rows = rows[:end.y + 1]
            rows[-1] = rows[-1][:end.x]
        if start is not None:
            rows = rows[start.y:]
            rows[0] = rows[0][start.x:]
        return "\n".join(rows), "\n"


class RowsPanel(Static):
    """Panel that draws its rows in blocks instead of one widget per row.

    Rows are parsed separately, so a stray tag in one cannot restyle the rest.
    """

    # Dragging a selection redraws the whole block on every mouse move.
    ROWS_PER_BLOCK = 50

    def rows(self) -> Iterator[str]:
        """Yield the markup of each row."""
        raise NotImplementedError

    def compose(self) -> ComposeResult:
        newline = self.render_str("\n")
        for joinable, group in groupby(map(self.render_str, self.rows()), self._joinable):
            rows = list(group)
            if joinable:
                for start in range(0, len(rows), self.ROWS_PER_BLOCK):
                    yield RowBlock(newline.join(rows[start:start + self.ROWS_PER_BLOCK]))
            else:
                yield from map(Static, rows)

    @staticmethod
    def _joinable(row) -> bool:
        """Whether a row is one line of text.

        Textual cannot copy a block that ends in a blank row, and a double-click
        must select all the lines of a multi-line row.
        """
        return bool(row) and "\n" not in row.plain
