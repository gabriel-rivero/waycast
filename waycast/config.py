"""Paths, trigger word, PATH resolution, and persistent runner state."""

from __future__ import annotations

import json
import os
import shutil
import tomllib
from datetime import datetime
from pathlib import Path

APP = "waycast"
DEFAULT_TRIGGER = "wc"
EXTRA_PATH = ["~/.local/bin", "~/bin", "/usr/local/bin", "/usr/bin", "/bin"]


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / APP


def state_path() -> Path:
    return state_dir() / "state.json"


def log_path() -> Path:
    return state_dir() / "runner.log"


def trigger() -> str:
    value = os.environ.get("WAYCAST_TRIGGER", DEFAULT_TRIGGER).strip()
    return value or DEFAULT_TRIGGER


def default_dir() -> str:
    value = os.environ.get("WAYCAST_DIR")
    return os.path.expanduser(value) if value else str(Path.home())


def search_path() -> str:
    parts = os.environ.get("PATH", "").split(os.pathsep)
    for entry in EXTRA_PATH:
        entry = os.path.expanduser(entry)
        if entry not in parts:
            parts.append(entry)
    fnm_root = Path.home() / ".local" / "share" / "fnm" / "node-versions"
    for candidate in sorted(fnm_root.glob("*/installation/bin"), reverse=True):
        value = str(candidate)
        if value not in parts:
            parts.append(value)
    default_bin = Path.home() / ".local" / "share" / "fnm" / "aliases" / "default" / "bin"
    if default_bin.exists() and str(default_bin) not in parts:
        parts.append(str(default_bin))
    return os.pathsep.join(part for part in parts if part)


def which(name: str) -> str | None:
    return shutil.which(name, path=search_path())


def env() -> dict[str, str]:
    result = dict(os.environ)
    result["PATH"] = search_path()
    return result


def load_state() -> dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    try:
        state_dir().mkdir(parents=True, exist_ok=True)
        state_path().write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


def log(message: str) -> None:
    try:
        state_dir().mkdir(parents=True, exist_ok=True)
        with log_path().open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")
    except OSError:
        pass


def app_config_path() -> Path:
    return Path(
        os.environ.get("WAYCAST_APP_CONFIG", str(Path.home() / ".config" / "waycast" / "config.toml"))
    ).expanduser()


def _app_config() -> dict:
    try:
        with app_config_path().open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def harness() -> str:
    override = os.environ.get("WAYCAST_HARNESS")
    if override:
        return override.strip().lower()
    return str((_app_config().get("harness") or {}).get("adapter") or "opencode").strip().lower()


def command_code_bin() -> str | None:
    override = os.environ.get("WAYCAST_CMD")
    if override:
        found = which(override)
        if found:
            return found
        if Path(override).exists():
            return override
    found = which("cmd") or which("command-code")
    if found:
        return found
    base = Path.home() / ".local" / "share" / "fnm" / "node-versions"
    for candidate in sorted(base.glob("*/installation/bin/cmd"), reverse=True):
        if candidate.exists():
            return str(candidate)
    return None


def command_code_yolo() -> bool:
    override = os.environ.get("WAYCAST_CC_YOLO")
    if override is not None:
        return _as_bool(override)
    return _as_bool((_app_config().get("commandcode") or {}).get("yolo", False))


def command_code_timeout() -> int:
    override = os.environ.get("WAYCAST_CC_TIMEOUT")
    if override:
        return int(override)
    return int((_app_config().get("commandcode") or {}).get("timeout", 180))


def command_templates() -> dict:
    section = _app_config().get("command") or {}
    return {str(key): str(value) for key, value in section.items()}
