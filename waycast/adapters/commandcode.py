"""Command Code harness adapter (headless `cmd -p`).

Command Code has no server API for sessions, so this adapter keeps a small local
session registry and uses `--continue` to keep continuity per directory. Headless
runs block tools by default; `yolo` in the config explicitly allows them.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from .base import AdapterError, Session


def _now() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


class CommandCodeAdapter:
    name = "commandcode"

    def __init__(self, binary: str | None = None, yolo: bool | None = None, timeout: int | None = None):
        self.bin = binary or config.command_code_bin()
        self.yolo = config.command_code_yolo() if yolo is None else yolo
        self.timeout = timeout or config.command_code_timeout()

    def available(self) -> bool:
        return self.bin is not None

    def _run(self, argv: list[str], timeout: int | None = None) -> str:
        if not self.bin:
            raise AdapterError("cmd not found (set WAYCAST_CMD)")
        environment = config.env()
        environment["PATH"] = str(Path(self.bin).parent) + os.pathsep + environment.get("PATH", "")
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout or self.timeout,
                env=environment,
            )
        except subprocess.TimeoutExpired as error:
            raise AdapterError("command code timed out") from error
        except OSError as error:
            raise AdapterError(f"cannot run cmd: {error}") from error
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise AdapterError(detail[:400] or f"cmd failed ({proc.returncode})")
        return (proc.stdout or "").strip()

    def info(self) -> dict:
        return {"harness": self.name, "binary": self.bin}

    def generate(self, prompt: str, model: dict | None = None) -> str:
        return self._run([self.bin, "-p", "--skip-onboarding", prompt])

    # ---- local session registry ----------------------------------------

    def _registry_path(self) -> Path:
        return config.state_dir() / "commandcode_sessions.json"

    def _with_registry(self, mutate):
        path = self._registry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            try:
                data = json.load(handle)
            except json.JSONDecodeError:
                data = {"sessions": {}}
            data.setdefault("sessions", {})
            result = mutate(data)
            handle.seek(0)
            handle.truncate()
            json.dump(data, handle, indent=2)
            handle.flush()
            fcntl.flock(handle, fcntl.LOCK_UN)
        return result

    @staticmethod
    def _to_session(entry: dict) -> Session:
        return Session(
            id=entry.get("id", ""),
            title=entry.get("title", "") or "",
            directory=entry.get("directory", "") or "",
            running=False,
            outcome=entry.get("outcome", "") or "",
            updated=int(entry.get("updated") or 0),
        )

    def create_session(self, directory: str, title: str = "") -> Session:
        def mutate(data):
            session_id = "cc-" + uuid.uuid4().hex[:12]
            entry = {
                "id": session_id,
                "title": title or "",
                "directory": directory,
                "updated": _now(),
                "started": False,
                "pending": [],
            }
            data["sessions"][session_id] = entry
            return entry

        return self._to_session(self._with_registry(mutate))

    def get_session(self, session_id: str) -> Session:
        entry = self._with_registry(lambda data: data["sessions"].get(session_id))
        if not entry:
            raise AdapterError(f"no session {session_id}")
        return self._to_session(entry)

    def list_sessions(self, limit: int = 8) -> list[Session]:
        entries = self._with_registry(lambda data: list(data["sessions"].values()))
        entries.sort(key=lambda item: item.get("updated") or 0, reverse=True)
        return [self._to_session(item) for item in entries[:limit]]

    def active_sessions(self) -> list[Session]:
        return []

    def interrupt(self, session_id: str) -> None:
        raise AdapterError("command code sessions run in a terminal; close it or press Ctrl-C")

    def pending_permissions(self) -> list[dict]:
        return []

    def reply_permission(self, session_id: str, request_id: str, decision: str, message: str = "") -> None:
        raise AdapterError("command code has no out-of-band permission queue")

    def pending_forms(self, session_id: str) -> list[dict]:
        return []

    def synthetic(
        self,
        session_id: str,
        text: str,
        description: str = "",
        resume: bool = True,
        dedupe_id: str | None = None,
    ) -> dict:
        def mutate(data):
            entry = data["sessions"].setdefault(
                session_id,
                {"id": session_id, "directory": "", "updated": _now(), "started": False, "pending": []},
            )
            entry.setdefault("pending", []).append(text)
            entry["updated"] = _now()
            return True

        self._with_registry(mutate)
        return {"queued": True}

    # ---- terminal commands ---------------------------------------------

    def task_argv(self, session: Session, task: str) -> list[str]:
        def mutate(data):
            entry = data["sessions"].setdefault(
                session.id,
                {
                    "id": session.id,
                    "title": session.title,
                    "directory": session.directory,
                    "updated": _now(),
                    "started": False,
                    "pending": [],
                },
            )
            was_started = bool(entry.get("started"))
            pending = list(entry.get("pending") or [])
            entry["pending"] = []
            entry["started"] = True
            entry["updated"] = _now()
            text = "\n\n".join(pending + [task]) if pending else task
            return was_started, text

        was_started, text = self._with_registry(mutate)
        argv = [self.bin, "-p", "--skip-onboarding"]
        if was_started:
            argv.append("--continue")
        if self.yolo:
            argv.append("--yolo")
        argv.append(text)
        return argv

    def transcript_argv(self, session: Session) -> list[str]:
        entry = self._with_registry(lambda data: data["sessions"].get(session.id))
        argv = [self.bin]
        if entry and entry.get("started"):
            argv.append("--continue")
        return argv
