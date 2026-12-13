"""Generic command-template adapter.

Wire any CLI harness (Hermes, OpenClaw, your own tool) without vendor-specific
code. Templates take `{prompt}` (always passed as a single argument) and `{cwd}`.

    [harness]
    adapter = "command"

    [command]
    generate = "mytool ask {prompt}"
    task = "mytool run {prompt}"
    transcript = "mytool sessions"
"""

from __future__ import annotations

import fcntl
import json
import shlex
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from .base import AdapterError, Session

PRESETS = {
    "hermes": {
        "generate": "hermes chat -q {prompt}",
        "task": "hermes chat -q {prompt}",
        "transcript": "hermes --continue",
    },
    "openclaw": {
        "generate": "openclaw agent exec {prompt}",
        "task": "openclaw agent exec --cwd {cwd} {prompt}",
        "transcript": "openclaw resume",
    },
}


def _now() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def render(template: str, prompt: str, cwd: str) -> list[str]:
    if not template.strip():
        raise AdapterError("command template is empty")
    argv: list[str] = []
    for token in shlex.split(template):
        if token == "{prompt}":
            argv.append(prompt)
        elif token == "{cwd}":
            argv.append(cwd)
        else:
            argv.append(token.replace("{prompt}", prompt).replace("{cwd}", cwd))
    return argv


class CommandAdapter:
    name = "command"

    def __init__(self, templates: dict | None = None, timeout: int | None = None):
        values = templates if templates is not None else config.command_templates()
        self.generate_template = values.get("generate", "")
        self.task_template = values.get("task", self.generate_template)
        self.transcript_template = values.get("transcript", "")
        self.timeout = int(values.get("timeout", timeout or 180))
        self._registry_path = config.state_dir() / "command_sessions.json"

    def available(self) -> bool:
        return bool(self.generate_template.strip())

    def _run(self, argv: list[str], timeout: int | None = None) -> str:
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout or self.timeout,
                env=config.env(),
            )
        except subprocess.TimeoutExpired as error:
            raise AdapterError("command harness timed out") from error
        except OSError as error:
            raise AdapterError(f"cannot run command harness: {error}") from error
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise AdapterError(detail[:400] or f"command harness failed ({proc.returncode})")
        return (proc.stdout or "").strip()

    def info(self) -> dict:
        return {"harness": self.name, "generate": self.generate_template}

    def generate(self, prompt: str, model: dict | None = None) -> str:
        return self._run(render(self.generate_template, prompt, config.default_dir()))

    # ---- local session registry ----------------------------------------

    def _with_registry(self, mutate):
        path = self._registry_path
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
            updated=int(entry.get("updated") or 0),
        )

    def create_session(self, directory: str, title: str = "") -> Session:
        def mutate(data):
            session_id = "cmd-" + uuid.uuid4().hex[:12]
            entry = {
                "id": session_id,
                "title": title or "",
                "directory": directory,
                "updated": _now(),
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
        raise AdapterError("command harness sessions run in a terminal; close it or press Ctrl-C")

    def pending_permissions(self) -> list[dict]:
        return []

    def reply_permission(self, session_id: str, request_id: str, decision: str, message: str = "") -> None:
        raise AdapterError("command harness has no out-of-band permission queue")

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
                {"id": session_id, "directory": "", "updated": _now(), "pending": []},
            )
            entry.setdefault("pending", []).append(text)
            entry["updated"] = _now()
            return True

        self._with_registry(mutate)
        return {"queued": True}

    def task_argv(self, session: Session, task: str) -> list[str]:
        def mutate(data):
            entry = data["sessions"].setdefault(
                session.id,
                {
                    "id": session.id,
                    "title": session.title,
                    "directory": session.directory,
                    "updated": _now(),
                    "pending": [],
                },
            )
            pending = list(entry.get("pending") or [])
            entry["pending"] = []
            entry["updated"] = _now()
            return "\n\n".join(pending + [task]) if pending else task

        text = self._with_registry(mutate)
        cwd = session.directory or config.default_dir()
        return render(self.task_template, text, cwd)

    def transcript_argv(self, session: Session) -> list[str]:
        if not self.transcript_template.strip():
            raise AdapterError("no transcript template configured")
        return render(self.transcript_template, "", session.directory or config.default_dir())
