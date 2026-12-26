"""Tests for the neofetch modes: the intro plays while data is collected."""

import importlib
import io
import re
import signal
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from hermes_hud import neofetch_base

# Mode -> a closing phrase built from the fixture's session data
MODES = {
    "neofetch_ai": "45 thoughts",
    "neofetch_br": "45 messages exchanged",
    "neofetch_fsociety": "45 interactions",
    "neofetch_anime": "45 messages across",
}
ANSI = re.compile(r"\033\[[0-9;]*m")


class _Screen(io.StringIO):
    """Stdout stand-in that signals once visible text has been written."""

    def __init__(self):
        super().__init__()
        self.has_text = threading.Event()

    def write(self, text):
        if ANSI.sub("", text).strip():
            self.has_text.set()
        return super().write(text)


def _load(mode, monkeypatch):
    """Return a neofetch mode without typing delays, and the screen it prints to."""
    module = importlib.import_module(f"hermes_hud.{mode}")
    no_delay = SimpleNamespace(sleep=lambda seconds: None)
    monkeypatch.setattr(neofetch_base, "time", no_delay)
    monkeypatch.setattr(module, "time", no_delay)
    screen = _Screen()
    monkeypatch.setattr(sys, "stdout", screen)
    return module, screen


@pytest.mark.parametrize("mode", MODES)
def test_text_appears_before_collection_finishes(mode, env_override, monkeypatch):
    module, screen = _load(mode, monkeypatch)
    collect_all = neofetch_base.collect_all
    seen = []

    def collect_after_first_text():
        seen.append(screen.has_text.wait(10))
        return collect_all()

    monkeypatch.setattr(neofetch_base, "collect_all", collect_after_first_text)
    module.main()

    assert seen == [True]
    assert MODES[mode] in ANSI.sub("", screen.getvalue())


@pytest.mark.parametrize("mode", MODES)
def test_collector_error_reaches_the_caller(mode, env_override, monkeypatch):
    module, _ = _load(mode, monkeypatch)

    def broken():
        raise RuntimeError("corrections are broken")

    monkeypatch.setattr(neofetch_base, "collect_corrections", broken)
    with pytest.raises(RuntimeError, match="corrections are broken"):
        module.main()


def test_interrupt_during_intro_does_not_wait_for_collectors(env_override):
    script = """
import threading
from hermes_hud import neofetch_base, neofetch_br

started = threading.Event()

def stuck():
    started.set()
    threading.Event().wait()

def interrupted(*args):
    started.wait()
    raise KeyboardInterrupt

neofetch_base.collect_all = stuck
neofetch_br.slow_print = interrupted
neofetch_br.main()
"""
    result = subprocess.run([sys.executable, "-c", script],
                            capture_output=True, text=True, timeout=30)

    assert result.returncode == -signal.SIGINT
    assert result.stderr.rstrip().endswith("KeyboardInterrupt")
