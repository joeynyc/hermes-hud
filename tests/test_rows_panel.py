"""RowsPanel draws rows in blocks but keeps them selectable one by one."""

import asyncio
import sys
from types import SimpleNamespace

import pytest
from textual.app import App
from textual.geometry import Offset

from hermes_hud.widgets import RowBlock, RowsPanel


class _Panel(RowsPanel):
    def __init__(self, *rows):
        super().__init__()
        self._rows = rows

    def rows(self):
        yield from self._rows


def _double_click(y, *rows):
    """Return the copied text and the selections after a double-click on line `y`."""

    class PanelApp(App):
        def compose(self):
            yield _Panel(*rows)

    async def go():
        app = PanelApp()
        async with app.run_test(size=(20, 10)) as pilot:
            block, region = app.screen.get_widget_at(15, y)
            await pilot.double_click(block, offset=(15, y - region.y))
            await pilot.pause()
            # older Textual versions keep the newline after the last row
            text = app.screen.get_selected_text().rstrip("\n")
            return text, list(app.screen.selections.values())

    return asyncio.run(go())


def test_every_row_is_drawn_once_and_in_order():
    rows = [f"row {i}" if i % 70 else "" for i in range(250)] + ["", ""]
    text = "\n".join(str(block.render()) for block in _Panel(*rows).compose())
    assert text.split("\n") == rows


@pytest.mark.parametrize("y, copied", [
    (0, "title"),
    (1, ""),
    (2, "second"),
    (3, "a row that wraps onto the next line"),
    (4, "a row that wraps onto the next line"),
    (5, "last"),
    (6, ""),
])
def test_double_click_selects_only_the_clicked_row(y, copied):
    pytest.importorskip("textual.selection")
    rows = ("title", "", "[bold]second[/bold]",
            "a row that wraps onto the next line", "last", "")
    assert _double_click(y, *rows)[0] == copied


@pytest.mark.parametrize("y", [1, 2])
def test_double_click_selects_all_lines_of_a_multi_line_row(y):
    selection = pytest.importorskip("textual.selection")
    _, selections = _double_click(y, "before", "two\nlines", "after")
    assert selections == [selection.SELECT_ALL]


@pytest.mark.parametrize("start, end, copied", [
    (None, None, "first\nsecond\nthird"),
    ((2, 0), None, "rst\nsecond\nthird"),
    (None, (3, 1), "first\nsec"),
    ((2, 0), (3, 2), "rst\nsecond\nthi"),
    ((1, 1), (4, 1), "eco"),
])
def test_copying_keeps_every_selected_row(start, end, copied):
    selection = pytest.importorskip("textual.selection")
    (block,) = _Panel("first", "second", "third").compose()
    offsets = [offset and Offset(*offset) for offset in (start, end)]
    assert block.get_selection(selection.Selection(*offsets)) == (copied, "\n")


def test_double_click_is_harmless_without_text_selection(monkeypatch):
    # Textual 1.x has neither text_select_all nor textual.selection
    monkeypatch.delattr("textual.widget.Widget.text_select_all", raising=False)
    monkeypatch.setitem(sys.modules, "textual.selection", None)
    RowBlock("x").on_click(SimpleNamespace(chain=2))
