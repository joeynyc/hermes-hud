"""Health panel — API keys, services, system status."""

from __future__ import annotations

from collections.abc import Iterator

from ..collectors.health import HealthState
from . import RowsPanel

# Provider → primary API key name
_PROVIDER_KEY_MAP = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "fireworks": "FIREWORKS_API_KEY",
    "xai": "XAI_API_KEY",
}
_ALWAYS_CRITICAL = {"TELEGRAM_BOT_TOKEN"}


def _critical_keys(provider: str) -> set[str]:
    """Return the set of key names considered critical for the given provider."""
    primary = _PROVIDER_KEY_MAP.get(provider.lower(), "ANTHROPIC_API_KEY")
    return {primary} | _ALWAYS_CRITICAL


class HealthPanel(RowsPanel):
    """Panel showing system health status."""

    DEFAULT_CSS = """
    HealthPanel {
        height: auto;
        padding: 1 2;
    }
    """

    def __init__(self, health: HealthState, **kwargs):
        super().__init__(**kwargs)
        self.health = health

    def rows(self) -> Iterator[str]:
        h = self.health

        # Overall status
        if h.all_healthy:
            yield "[bold green]⚿ SYSTEM HEALTH — ALL OK[/bold green]"
        else:
            problems = h.keys_missing + sum(1 for s in h.services if not s.running)
            yield f"[bold yellow]⚿ SYSTEM HEALTH — {problems} ISSUE{'S' if problems != 1 else ''}[/bold yellow]"
        yield ""

        # Model & Provider
        yield (
            f"  Model: [bold]{h.config_provider}/{h.config_model}[/bold]"
        )
        db_size = f"{h.state_db_size / 1024 / 1024:.1f} MB" if h.state_db_size else "?"
        yield (
            f"  State DB: {'[green]exists[/green]' if h.state_db_exists else '[red]missing[/red]'}"
            f" ({db_size})"
        )
        yield ""

        # API Keys
        yield "  [bold underline]API Keys[/bold underline]"
        for key in h.keys:
            if key.present:
                yield f"  [green]✔ {key.name}[/green]"
            else:
                note = f" — {key.note}" if key.note else ""
                yield f"  [red]✗ {key.name}[/red][dim]{note}[/dim]"
        yield (
            f"  [dim]{h.keys_ok} configured, {h.keys_missing} missing[/dim]"
        )
        yield ""

        # Services
        yield "  [bold underline]Services[/bold underline]"
        for svc in h.services:
            if svc.running:
                pid_str = f" (pid {svc.pid})" if svc.pid else ""
                yield f"  [green]✔ {svc.name}{pid_str}[/green]"
            else:
                note = f" — {svc.note}" if svc.note else ""
                yield f"  [red]✗ {svc.name}[/red][dim]{note}[/dim]"
        yield ""

        # Quick diagnostics
        yield "  [bold underline]Diagnostics[/bold underline]"

        if not h.hermes_dir_exists:
            yield "  [red bold]✗ ~/.hermes directory not found![/red bold]"

        critical = _critical_keys(h.config_provider)
        missing_critical = []
        missing_optional = []
        for k in h.keys:
            if not k.present:
                if k.name in critical:
                    missing_critical.append(k)
                else:
                    missing_optional.append(k)
        if missing_critical:
            for k in missing_critical:
                yield f"  [red bold]⚠ {k.name} missing — core functionality affected[/red bold]"
        if missing_optional:
            names = ", ".join(k.name for k in missing_optional)
            yield f"  [yellow]◐ Optional keys not set: {names}[/yellow]"

        dead_services = [s for s in h.services if not s.running and "unavailable" not in (s.note or "")]
        if dead_services:
            for s in dead_services:
                yield f"  [yellow]◐ {s.name} not running[/yellow]"

        if h.all_healthy and not missing_optional:
            yield "  [green]All systems nominal.[/green]"
        elif h.all_healthy:
            yield "  [green]Core systems OK. Optional keys above can be added when needed.[/green]"
