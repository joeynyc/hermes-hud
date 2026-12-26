"""Parse Hermes config.yaml."""

from __future__ import annotations

import os
from pathlib import Path

from ..models import ConfigState
from .utils import default_hermes_dir, load_yaml, read_text_safe


def _parse_yaml_simple(text: str) -> dict:
    """Minimal YAML parser for flat/simple structures when PyYAML isn't available."""
    result = {}
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" in stripped:
            key, _, val = stripped.partition(":")
            val = val.strip()
            if val:
                result[key.strip()] = val
    return result


def collect_config(hermes_dir: str | None = None) -> ConfigState:
    """Collect configuration state."""
    if hermes_dir is None:
        hermes_dir = default_hermes_dir(hermes_dir)

    content = read_text_safe(Path(hermes_dir) / "config.yaml")
    if not content:
        return ConfigState()

    try:
        data = load_yaml(content)
    except Exception:  # malformed YAML, or PyYAML not installed
        data = _parse_yaml_simple(content)

    if not isinstance(data, dict):
        return ConfigState()

    # YAML keys present with a null value yield None — normalize to {} so a
    # bare "toolsets:" or "model:" line can't poison downstream consumers.
    model_section = data.get("model") or {}
    agent_section = data.get("agent") or {}
    terminal_section = data.get("terminal") or {}
    compression_section = data.get("compression") or {}
    checkpoints_section = data.get("checkpoints") or {}
    memory_section = data.get("memory") or {}

    toolsets = data.get("toolsets") or []
    if isinstance(toolsets, str):
        toolsets = [toolsets]
    elif not isinstance(toolsets, list):
        toolsets = [str(toolsets)]
    else:
        toolsets = [str(t) for t in toolsets]

    return ConfigState(
        model=model_section.get("default", "") if isinstance(model_section, dict) else str(model_section),
        provider=model_section.get("provider", "") if isinstance(model_section, dict) else "",
        toolsets=toolsets,
        backend=terminal_section.get("backend", "") if isinstance(terminal_section, dict) else "",
        max_turns=agent_section.get("max_turns", 0) if isinstance(agent_section, dict) else 0,
        compression_enabled=compression_section.get("enabled", False) if isinstance(compression_section, dict) else False,
        checkpoints_enabled=checkpoints_section.get("enabled", False) if isinstance(checkpoints_section, dict) else False,
        memory_char_limit=memory_section.get("memory_char_limit", 2200) if isinstance(memory_section, dict) else 2200,
        user_char_limit=memory_section.get("user_char_limit", 1375) if isinstance(memory_section, dict) else 1375,
    )
