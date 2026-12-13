"""Adapter selection."""

from __future__ import annotations


def create(name: str | None = None):
    from .. import config

    chosen = (name or config.harness()).lower()
    if chosen in {"commandcode", "command-code", "cmd"}:
        from .commandcode import CommandCodeAdapter

        return CommandCodeAdapter()
    if chosen in {"command", "custom", "cli"}:
        from .command import CommandAdapter

        return CommandAdapter()
    from .opencode import OpenCodeAdapter

    return OpenCodeAdapter()
