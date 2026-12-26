"""The snapshot history is read from its end; the result must match a full parse."""

import json

import pytest

import hermes_hud.snapshot as snapshot_mod


def _record(i, category="general"):
    return {"timestamp": f"2026-01-{i:02d}T00:00:00", "sessions": i, "categories": [category]}


def _line(i, category="general"):
    return json.dumps(_record(i, category), ensure_ascii=False).encode()


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot_mod, "SNAPSHOT_DIR", str(tmp_path))
    return tmp_path / "snapshots.jsonl"


def test_missing_history(history):
    assert snapshot_mod.load_last_two_snapshots() == []


@pytest.mark.parametrize(
    "content, expected, total",
    [
        (b"", [], 0),
        (b"\n\n", [], 0),
        (_line(1) + b"\n", [1], 1),
        (_line(1) + b"\n" + _line(2) + b"\n" + _line(3) + b"\n", [2, 3], 3),
        (_line(1) + b"\n" + _line(2), [1, 2], 2),
        (b"\n" + _line(1) + b"\n\n  \n" + _line(2) + b"\n\n", [1, 2], 2),
        (_line(1) + b"\r\n" + _line(2) + b"\r\n" + _line(3) + b"\r\n", [2, 3], 3),
        # interrupted write at the end of the file
        (_line(1) + b"\n" + _line(2) + b"\n" + _line(3)[:30], [1, 2], 2),
        # interrupted write that the next snapshot was appended to
        (_line(1) + b"\n" + _line(2) + b"\n" + _line(3)[:30] + _line(4) + b"\n", [1, 2], 2),
        (_line(1) + b"\nbad}\n" + _line(2) + b"\n{bad\n\xff\xfe\n[]\nnull\n", [1, 2], 2),
        # braces inside a value are not damage
        (_line(1, "a{b}") + b"\n" + _line(2, "{") + b"\n" + _line(3, "}") + b"\n", [2, 3], 3),
    ],
    ids=[
        "empty", "only-blank", "one", "three", "no-final-newline", "blank-lines", "crlf",
        "truncated-last", "appended-to-truncated", "corrupt-tail", "braces-in-values",
    ],
)
def test_history_contents(history, content, expected, total):
    history.write_bytes(content)
    assert [s["sessions"] for s in snapshot_mod.load_last_two_snapshots()] == expected
    assert snapshot_mod.count_snapshots() == total


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_records_split_at_every_block_offset(history, monkeypatch, newline):
    """Records longer than a block, with multi-byte text and newlines on block borders."""
    records = [_record(1), _record(2, "é漢🜂" * 5), _record(3, "🜂漢é" * 5)]
    history.write_bytes(
        b"".join(json.dumps(r, ensure_ascii=False).encode() + newline for r in records)
    )
    for block in range(1, history.stat().st_size + 2):
        monkeypatch.setattr(snapshot_mod, "_TAIL_BLOCK", block)
        assert snapshot_mod.load_last_two_snapshots() == records[1:], block
