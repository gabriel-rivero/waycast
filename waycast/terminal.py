"""Terminal discovery and launch, always with a hold flag so output is readable."""

from __future__ import annotations

import os
import subprocess

from . import config

TERMINALS = {
    "konsole": ["--hold", "-e"],
    "alacritty": ["--hold", "-e"],
    "kitty": ["--hold"],
    "wezterm": ["start", "--"],
    "xterm": ["-hold", "-e"],
}
ORDER = ["konsole", "alacritty", "kitty", "wezterm", "xterm"]


def find_terminal() -> tuple[str | None, list[str]]:
    override = os.environ.get("WAYCAST_TERMINAL")
    if override:
        name = os.path.basename(override)
        path = config.which(override)
        if path:
            return path, TERMINALS.get(name, ["-e"])
    for name in ORDER:
        path = config.which(name)
        if path:
            return path, TERMINALS[name]
    return None, []


def launch(argv: list[str], cwd: str) -> bool:
    terminal, args = find_terminal()
    if terminal is None:
        return False
    try:
        subprocess.Popen(
            [terminal, *args, *argv],
            cwd=cwd or config.default_dir(),
            env=config.env(),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
        )
        return True
    except OSError as error:
        config.log(f"terminal launch failed: {error}")
        return False
