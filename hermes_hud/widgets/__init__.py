"""Hermes HUD widgets."""

from __future__ import annotations

from collections.abc import Iterator

from textual.app import ComposeResult
from textual.widgets import Static

# Shared capacity bar color thresholds used across overview, profiles, and boot screen
CAPACITY_RED_PCT = 90
CAPACITY_YELLOW_PCT = 70


def escape_markup(text) -> str:
    """Escape [ in user data so Textual never interprets it as markup."""
    return str(text).replace("[", "\\[")


class RowsPanel(Static):
    """Panel that draws all its rows in a single Static.

    Rows are parsed separately, so a stray tag in one cannot restyle the rest.
    """

    def rows(self) -> Iterator[str]:
        """Yield the markup of each row."""
        raise NotImplementedError

    def compose(self) -> ComposeResult:
        rows = [self.render_str(row) for row in self.rows()]
        yield Static(self.render_str("\n").join(rows))
