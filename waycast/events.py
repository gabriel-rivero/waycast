"""System event bridge: turn device/build events into harness synthetic messages.

An event is a dict: kind, device, directory, status, message, session, resume.
Rules live in ~/.config/waycast/events.toml and map an event to a prompt sent to
an agent session. Synthetic messages are how the harness receives input the user
did not type (its documented purpose), and `resume` starts the agent.
"""

from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path

from . import config, notify
from .adapters import create
from .adapters.base import AdapterError


def config_path() -> Path:
    return Path(
        os.environ.get("WAYCAST_EVENTS_CONFIG", str(Path.home() / ".config" / "waycast" / "events.toml"))
    ).expanduser()


def load(path: Path | None = None) -> dict:
    path = path or config_path()
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle)


def rules(path: Path | None = None) -> list[dict]:
    return list(load(path).get("rule") or [])


def defaults(path: Path | None = None) -> dict:
    events = load(path).get("events") or {}
    return {
        "directory": str(events.get("directory") or config.default_dir()),
        "resume": bool(events.get("resume", True)),
    }


def _format(template: str, values: dict) -> str:
    merged = {
        "kind": "",
        "device": "",
        "directory": config.default_dir(),
        "status": "",
        "message": "",
        "host": os.uname().nodename,
    }
    merged.update(values)
    try:
        return template.format(**merged)
    except (KeyError, IndexError, ValueError):
        return template


def _matches(rule: dict, event: dict) -> bool:
    kind = rule.get("kind")
    if kind and kind != event.get("kind"):
        return False
    needle = str(rule.get("match") or "").strip().lower()
    if needle:
        haystack = " ".join(
            str(event.get(key, "")) for key in ("device", "message", "status", "directory")
        ).lower()
        if needle not in haystack:
            return False
    return True


def select_rule(rule_list: list[dict], event: dict) -> dict | None:
    for rule in rule_list:
        if _matches(rule, event):
            return rule
    return None


def _event_session(adapter, directory: str):
    state = config.load_state()
    sessions = state.setdefault("event_sessions", {})
    session_id = sessions.get(directory)
    if session_id:
        try:
            return adapter.get_session(session_id)
        except AdapterError:
            pass
    session = adapter.create_session(directory, "waycast events")
    sessions[directory] = session.id
    config.save_state(state)
    return session


def send(
    event: dict,
    *,
    adapter=None,
    path: Path | None = None,
    raw: bool = False,
    dry_run: bool = False,
) -> dict:
    adapter = adapter or create()
    base = defaults(path)
    ev = dict(event)
    ev.setdefault("directory", base["directory"])
    if not ev.get("directory"):
        ev["directory"] = base["directory"]
    resume = ev.get("resume", base["resume"])
    session_id = str(ev.get("session") or "")
    message = str(ev.get("message") or "")

    rule_list = rules(path)
    if not raw and rule_list:
        rule = select_rule(rule_list, ev)
        if rule is None:
            return {"sent": False, "reason": "no rule matched"}
        message = _format(str(rule.get("prompt") or "{message}"), {**base, **ev})
        ev["directory"] = str(rule.get("directory") or ev["directory"] or base["directory"])
        session_id = str(rule.get("session") or session_id)
        if rule.get("resume") is not None:
            resume = bool(rule.get("resume"))

    if not message:
        subject = ev.get("device") or ev.get("status") or "update"
        message = f"{ev.get('kind', 'event')}: {subject}"

    plan = {
        "session": session_id,
        "directory": ev["directory"],
        "message": message,
        "resume": bool(resume),
    }
    if dry_run:
        return {"sent": False, "dry_run": True, **plan}
    if not adapter.available():
        raise AdapterError("opencode not found")

    if session_id:
        session = adapter.get_session(session_id)
    else:
        session = _event_session(adapter, ev["directory"])

    adapter.synthetic(
        session.id,
        message,
        description=str(ev.get("kind") or "event"),
        resume=bool(resume),
    )
    notify.send("waycast", f"event → {session.label}: {message[:120]}")
    result = {"sent": True, **plan, "session": session.id}
    if adapter.name != "opencode" and resume:
        result["note"] = "queued for the next task (no live session on this harness)"
    return result


def event_from_block(block: dict, kind: str = "device") -> dict | None:
    if block.get("ACTION") != "add":
        return None
    device = block.get("DEVNAME") or block.get("KERNEL") or ""
    subsystem = block.get("SUBSYSTEM") or "device"
    return {
        "kind": kind,
        "device": device,
        "message": f"{subsystem} {device} added",
    }


def watch(subsystem: str = "sound", kind: str = "device", dry_run: bool = False, adapter=None, path=None) -> None:
    udevadm = config.which("udevadm") or "udevadm"
    command = [udevadm, "monitor", "--udev", "--property", f"--subsystem-match={subsystem}"]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    adapter = adapter or create()
    block: dict = {}
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            if not line:
                event = event_from_block(block, kind)
                if event is not None:
                    try:
                        result = send(event, adapter=adapter, path=path, dry_run=dry_run)
                        print(result, flush=True)
                    except AdapterError as error:
                        print(f"waycast-event: {error}", flush=True)
                block = {}
                continue
            if line.startswith(("KERNEL[", "UDEV [")):
                continue
            key, separator, value = line.partition("=")
            if separator:
                block[key] = value
    finally:
        proc.terminate()
