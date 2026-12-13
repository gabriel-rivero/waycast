"""Adapter interface shared by every harness backend."""

from __future__ import annotations

from dataclasses import dataclass


class AdapterError(RuntimeError):
    pass


@dataclass
class Session:
    id: str
    title: str = ""
    directory: str = ""
    running: bool = False
    outcome: str = ""
    updated: int = 0

    @property
    def label(self) -> str:
        return self.title or self.id
