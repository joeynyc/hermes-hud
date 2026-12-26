"""Command-line entry point. Imports Textual only when the TUI is started."""

from __future__ import annotations

import os


def _check_hermes_data():
    """Check if Hermes data directory exists. Print helpful message if not."""
    from .collectors.utils import default_hermes_dir
    hermes_dir = default_hermes_dir()
    if not os.path.isdir(hermes_dir):
        print(f"No Hermes data found at {hermes_dir}")
        print()
        print("Hermes HUD reads from your agent's data directory to build the dashboard.")
        print("Without it, panels will be empty.")
        print()
        print("Options:")
        print(f"  1. Install and run Hermes first — data will appear at {hermes_dir}")
        print("  2. Set HERMES_HOME to point to an existing agent data directory:")
        print("     export HERMES_HOME=/path/to/your/.hermes")
        print()
        # Don't exit — let the TUI run anyway (panels will just be empty)


def main():
    """Entry point."""
    import sys

    if "--help" in sys.argv or "-h" in sys.argv:
        print("Usage: hermes-hud [OPTIONS]")
        print()
        print("  Interactive TUI dashboard for Hermes AI agent introspection.")
        print()
        print("Options:")
        print("  --text        Text summary to stdout (no TUI)")
        print("  --snapshot    Save a snapshot for diff tracking")
        print("  --neofetch    AI awakening neofetch (default theme)")
        print("  --ai          Alias for --neofetch")
        print("  --br          Blade Runner neofetch")
        print("  --fsociety    Mr. Robot / fsociety neofetch")
        print("  --anime       Mewtwo ASCII art neofetch")
        print("  -h, --help    Show this message")
        print()
        print("Environment:")
        print("  HERMES_HOME              Agent data directory (default: ~/.hermes)")
        print("  HERMES_HUD_PROJECTS_DIR  Projects scan directory (default: ~/projects)")
        print("  HERMES_HUD_NOBOOT        Skip boot animation in TUI")
        return

    if "--text" in sys.argv:
        from .collect import collect_all, print_summary
        print_summary(collect_all())
        return

    if "--snapshot" in sys.argv:
        from .snapshot import main as snapshot_main
        snapshot_main()
        return

    neofetch_map = {
        "--neofetch": "neofetch_ai",
        "--ai": "neofetch_ai",
        "--br": "neofetch_br",
        "--fsociety": "neofetch_fsociety",
        "--anime": "neofetch_anime",
    }
    for flag, module_name in neofetch_map.items():
        if flag in sys.argv:
            import importlib
            mod = importlib.import_module(f".{module_name}", package="hermes_hud")
            mod.main()
            return

    _check_hermes_data()
    from .hud import HermesHUD
    app = HermesHUD()
    app.run()
