"""Copy text to the clipboard using the first available mechanism.

Order: wl-copy (Wayland) -> xclip (X11) -> KDE Klipper over D-Bus.
A D-Bus runner has no display of its own, so this is how answers reach the user.
"""

from __future__ import annotations

import subprocess

from . import config


def copy(text: str) -> bool:
    if not text:
        return False
    wl_copy = config.which("wl-copy")
    if wl_copy and _pipe([wl_copy], text):
        return True
    xclip = config.which("xclip")
    if xclip and _pipe([xclip, "-selection", "clipboard"], text):
        return True
    qdbus = config.which("qdbus6") or config.which("qdbus")
    if qdbus:
        try:
            proc = subprocess.run(
                [qdbus, "org.kde.klipper", "/klipper", "setClipboardContents", text],
                env=config.env(),
                timeout=5,
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False


def _pipe(argv: list[str], text: str) -> bool:
    try:
        proc = subprocess.run(
            argv, input=text, text=True, env=config.env(), timeout=5, capture_output=True
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
