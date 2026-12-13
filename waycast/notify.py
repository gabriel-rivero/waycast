"""Desktop notifications with a log fallback (a D-Bus runner has no stdout)."""

from __future__ import annotations

import subprocess

from . import config


def send(title: str, body: str) -> None:
    config.log(f"notify: {title}: {body}")
    notify_send = config.which("notify-send")
    if not notify_send:
        return
    try:
        subprocess.run(
            [notify_send, "-a", "waycast", title, body],
            env=config.env(),
            timeout=5,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        pass
