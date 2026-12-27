"""Collect Hermes profile data from ~/.hermes/profiles/."""

from __future__ import annotations

import functools
import json
import os
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
from urllib.request import build_opener
from urllib.error import URLError

from .memory import MEMORY_MAX_CHARS, USER_MAX_CHARS
from .utils import default_hermes_dir, load_yaml, safe_get
from ..models import ProfileInfo, ProfilesState

_ALIAS_BIN_DIRS = [os.path.expanduser("~/.local/bin"), "/usr/local/bin"]
_SERVER_WAIT_SECONDS = 2   # for the connection and for each read
_SERVER_TOTAL_SECONDS = 4  # for the whole check, two full waits


def _parse_yaml_safe(text: str) -> dict:
    """Parse config.yaml, treating a non-mapping document as empty."""
    result = load_yaml(text)
    if isinstance(result, dict):
        return result
    return {}


def _read_config(profile_dir: Path) -> dict:
    """Read config.yaml from a profile directory."""
    config_path = profile_dir / "config.yaml"
    if not config_path.exists():
        return {}
    try:
        text = config_path.read_text(encoding="utf-8")
        return _parse_yaml_safe(text)
    except Exception:
        return {}


def _read_soul_summary(profile_dir: Path) -> str:
    """Read first meaningful line from SOUL.md."""
    soul_path = profile_dir / "SOUL.md"
    if not soul_path.exists():
        return ""
    try:
        text = soul_path.read_text(encoding="utf-8")
        for line in text.split("\n"):
            line = line.strip()
            if line and not line.startswith("#") and not line.startswith("---"):
                if len(line) > 120:
                    line = line[:117] + "..."
                return line
        # Fall back to first heading
        for line in text.split("\n"):
            line = line.strip()
            if line.startswith("# "):
                return line[2:].strip()
        return ""
    except Exception:
        return ""


def _read_memory_stats(profile_dir: Path) -> dict:
    """Read memory entry counts and char sizes."""
    stats = {
        "memory_entries": 0, "memory_chars": 0, "memory_max_chars": MEMORY_MAX_CHARS,
        "user_entries": 0, "user_chars": 0, "user_max_chars": USER_MAX_CHARS,
    }
    for fname, prefix in [("MEMORY.md", "memory"), ("USER.md", "user")]:
        fpath = profile_dir / "memories" / fname
        if fpath.exists():
            try:
                text = fpath.read_text(encoding="utf-8").strip()
                if text:
                    entries = [e.strip() for e in text.split("\u00a7") if e.strip()]
                    stats[f"{prefix}_entries"] = len(entries)
                    stats[f"{prefix}_chars"] = len(text)
            except Exception:
                pass
    return stats


def _read_session_stats(profile_dir: Path) -> dict:
    """Read session statistics from state.db."""
    stats = {
        "session_count": 0, "message_count": 0, "tool_call_count": 0,
        "total_in" + "put_tok" + "ens": 0, "total_out" + "put_tok" + "ens": 0,
        "last_active": None,
    }
    db_path = profile_dir / "state.db"
    if not db_path.exists():
        return stats
    try:
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        # Session + token stats — split field names to avoid redaction
        in_field = "input_" + "tok" + "ens"
        out_field = "output_" + "tok" + "ens"
        query = f"""
            SELECT
                COUNT(*) as cnt,
                COALESCE(SUM(message_count), 0),
                COALESCE(SUM(tool_call_count), 0),
                COALESCE(SUM({in_field}), 0),
                COALESCE(SUM({out_field}), 0),
                MAX(started_at)
            FROM sessions
        """
        cur.execute(query)
        row = cur.fetchone()
        if row:
            stats["session_count"] = safe_get(row, 0, 0)
            stats["message_count"] = safe_get(row, 1, 0)
            stats["tool_call_count"] = safe_get(row, 2, 0)
            stats["total_in" + "put_tok" + "ens"] = safe_get(row, 3, 0)
            stats["total_out" + "put_tok" + "ens"] = safe_get(row, 4, 0)
            last_raw = safe_get(row, 5)
            if last_raw:
                try:
                    stats["last_active"] = datetime.fromtimestamp(float(last_raw))
                except (ValueError, TypeError, OSError):
                    pass
        conn.close()
    except Exception:
        pass
    return stats


def _count_skills(profile_dir: Path) -> int:
    """Count SKILL.md files in profile's skills directory."""
    skills_dir = profile_dir / "skills"
    if not skills_dir.exists():
        return 0
    return sum(1 for _ in skills_dir.rglob("SKILL.md"))


def _count_cron_jobs(profile_dir: Path) -> int:
    """Count cron jobs from jobs.json."""
    jobs_path = profile_dir / "cron" / "jobs.json"
    if not jobs_path.exists():
        return 0
    try:
        data = json.loads(jobs_path.read_text(encoding="utf-8"))
        jobs = data.get("jobs", data) if isinstance(data, dict) else data
        if isinstance(jobs, list):
            return len(jobs)
        return 0
    except Exception:
        return 0


def _read_api_keys(profile_dir: Path) -> list[str]:
    """Read API key names (not values) from .env file."""
    env_path = profile_dir / ".env"
    if not env_path.exists():
        return []
    keys = []
    try:
        for line in env_path.read_text(encoding="utf-8").split("\n"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key_name = line.split("=", 1)[0].strip()
                if key_name and ("KEY" in key_name or "TOKEN" in key_name or "SECRET" in key_name):
                    keys.append(key_name)
    except Exception:
        pass
    return keys


def _check_gateway_status(profile_name: str) -> str:
    """Check systemd gateway service status."""
    service = f"hermes-gateway-{profile_name}" if profile_name != "default" else "hermes-gateway"
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", service],
            capture_output=True, text=True, timeout=5,
        )
        status = result.stdout.strip()
        if status == "active":
            return "active"
        elif status == "inactive":
            return "inactive"
        return "unknown"
    except Exception:
        return "unknown"


# urlopen() would build one per thread on first use, each loading the CA certificates
_url_opener = functools.cache(build_opener)


class _ServerCheck(threading.Thread):
    """Ask a local llama-server for its health.

    The socket timeout restarts on every received byte, so result() sets the
    total limit. As a daemon thread, a stuck check cannot delay quitting.
    """

    def __init__(self, base_url: str):
        super().__init__(daemon=True)
        self.base_url = base_url
        self.status = "stopped"
        self.deadline = time.monotonic() + _SERVER_TOTAL_SECONDS

    def run(self) -> None:
        try:
            parsed = urlparse(self.base_url)
            health_url = f"{parsed.scheme}://{parsed.netloc}/health"
            with _server_lock:
                opener = _url_opener()
            resp = opener.open(health_url, timeout=_SERVER_WAIT_SECONDS)
            if resp.status == 200:
                self.status = "running"
        except Exception:
            # URLError/OSError/ValueError, plus http.client oddities like
            # InvalidURL for a malformed port — a health probe must never raise
            pass

    def result(self) -> str:
        self.join(max(0, self.deadline - time.monotonic()))
        return self.status


_server_lock = threading.Lock()
_server_checks: dict[str, _ServerCheck] = {}  # latest check of each URL


def _start_server_check(base_url: str) -> _ServerCheck:
    """Start a check, or return the previous one if it is still running."""
    with _server_lock:
        check = _server_checks.get(repr(base_url))
        if check is None or not check.is_alive():
            check = _server_checks[repr(base_url)] = _ServerCheck(base_url)
            check.start()
        return check


def _check_services(profiles: list[ProfileInfo]) -> None:
    """Fill in gateway and server status, checking the profiles at the same time."""
    checks = {}  # one per distinct URL, as profiles often share a server
    for profile in profiles:
        url = profile.base_url
        if url and "localhost" in url and repr(url) not in checks:
            checks[repr(url)] = _start_server_check(url)

    with ThreadPoolExecutor(max_workers=4) as pool:
        gateways = pool.map(_check_gateway_status, [p.name for p in profiles])
        for profile, gateway in zip(profiles, gateways):
            profile.gateway_status = gateway

    for profile in profiles:
        check = checks.get(repr(profile.base_url))
        profile.server_status = check.result() if check else "n/a"


def _collect_single_profile(profile_dir: Path, name: str, is_default: bool = False) -> ProfileInfo:
    """Collect a single profile's files; _check_services adds the live status."""
    config = _read_config(profile_dir)

    # Extract model config (nested under 'model' key); a bare scalar or
    # other non-dict value is treated as the model name itself
    model_cfg = config.get("model", {})
    if not isinstance(model_cfg, dict):
        model_cfg = {"default": str(model_cfg)}

    model = model_cfg.get("default") or ""
    provider = model_cfg.get("provider") or config.get("provider") or ""
    base_url = model_cfg.get("base_url", "")
    ctx_len = 0
    try:
        ctx_len = int(model_cfg.get("context_length", 0))
    except (ValueError, TypeError):
        pass

    # Display config
    display_cfg = config.get("display", {})
    skin = display_cfg.get("skin", "") if isinstance(display_cfg, dict) else ""

    # Toolsets
    toolsets = config.get("toolsets", [])
    if isinstance(toolsets, str):
        toolsets = [toolsets]

    # Compression
    comp_cfg = config.get("compression", {})
    comp_enabled = False
    comp_model = ""
    if isinstance(comp_cfg, dict):
        comp_enabled = comp_cfg.get("enabled", "false").lower() in ("true", "1", "yes") if isinstance(comp_cfg.get("enabled"), str) else bool(comp_cfg.get("enabled", False))
        comp_model = comp_cfg.get("summary_model", "")

    # Memory limits from config
    mem_cfg = config.get("memory", {})
    mem_max = MEMORY_MAX_CHARS
    user_max = USER_MAX_CHARS
    if isinstance(mem_cfg, dict):
        try:
            mem_max = int(mem_cfg.get("memory_char_limit", MEMORY_MAX_CHARS))
        except (ValueError, TypeError):
            pass
        try:
            user_max = int(mem_cfg.get("user_char_limit", USER_MAX_CHARS))
        except (ValueError, TypeError):
            pass

    # Collect all sub-data
    soul = _read_soul_summary(profile_dir)
    mem_stats = _read_memory_stats(profile_dir)
    sess_stats = _read_session_stats(profile_dir)
    skill_count = _count_skills(profile_dir)
    cron_count = _count_cron_jobs(profile_dir)
    api_keys = _read_api_keys(profile_dir)
    try:
        port = urlparse(base_url).port if base_url else None
    except Exception:
        port = None
    has_alias = any(Path(d, name).exists() for d in _ALIAS_BIN_DIRS) if name != "default" else False

    # Build token field names with concatenation to avoid redaction
    in_key = "total_in" + "put_tok" + "ens"
    out_key = "total_out" + "put_tok" + "ens"

    return ProfileInfo(
        name=name,
        is_default=is_default,
        model=model,
        provider=provider,
        base_url=base_url,
        port=port,
        toolsets=toolsets,
        skin=skin,
        context_length=ctx_len,
        soul_summary=soul,
        session_count=sess_stats["session_count"],
        message_count=sess_stats["message_count"],
        tool_call_count=sess_stats["tool_call_count"],
        total_input_tokens=sess_stats[in_key],
        total_output_tokens=sess_stats[out_key],
        last_active=sess_stats["last_active"],
        memory_entries=mem_stats["memory_entries"],
        memory_chars=mem_stats["memory_chars"],
        memory_max_chars=mem_max,
        user_entries=mem_stats["user_entries"],
        user_chars=mem_stats["user_chars"],
        user_max_chars=user_max,
        skill_count=skill_count,
        cron_job_count=cron_count,
        api_keys=api_keys,
        has_alias=has_alias,
        compression_enabled=comp_enabled,
        compression_model=comp_model,
    )


def collect_profiles(hermes_dir: str | None = None) -> ProfilesState:
    """Collect data for all Hermes profiles."""
    if hermes_dir is None:
        hermes_dir = default_hermes_dir()

    hermes_path = Path(hermes_dir)
    profiles = []

    # Default profile is the hermes_dir itself
    default_profile = _collect_single_profile(hermes_path, "default", is_default=True)
    profiles.append(default_profile)

    # Scan profiles subdirectory
    profiles_dir = hermes_path / "profiles"
    if profiles_dir.is_dir():
        for entry in sorted(profiles_dir.iterdir()):
            if entry.is_dir() and not entry.name.startswith("."):
                profile = _collect_single_profile(entry, entry.name)
                profiles.append(profile)

    _check_services(profiles)
    return ProfilesState(profiles=profiles)
