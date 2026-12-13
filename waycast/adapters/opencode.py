"""OpenCode harness adapter.

Talks to the already-running OpenCode background server through the authenticated
`opencode api` client, so we never reimplement (or store) its auth token.
"""

from __future__ import annotations

import json
import subprocess

from .. import config
from .base import AdapterError, Session


class OpenCodeAdapter:
    name = "opencode"

    def __init__(self, binary: str | None = None):
        self.bin = binary or config.which("opencode")

    def available(self) -> bool:
        return self.bin is not None

    def _api(self, *args: str, data: dict | None = None, params: dict | None = None, timeout: int = 8) -> dict:
        if not self.bin:
            raise AdapterError("opencode not found on PATH")
        command = [self.bin, "api", *args]
        if data is not None:
            command += ["--data", json.dumps(data)]
        for key, value in (params or {}).items():
            command += ["--param", f"{key}={value}"]
        try:
            proc = subprocess.run(
                command, capture_output=True, text=True, timeout=timeout, env=config.env()
            )
        except subprocess.TimeoutExpired as error:
            raise AdapterError(f"opencode api timed out: {' '.join(args)}") from error
        except OSError as error:
            raise AdapterError(f"cannot run opencode: {error}") from error
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise AdapterError(detail[:400] or f"opencode api failed ({proc.returncode})")
        output = (proc.stdout or "").strip()
        if not output:
            return {}
        try:
            return json.loads(output)
        except json.JSONDecodeError as error:
            raise AdapterError(f"invalid JSON from opencode api: {output[:200]}") from error

    def info(self) -> dict:
        return self._api("server.info", timeout=5)

    def list_sessions(self, limit: int = 8) -> list[Session]:
        payload = self._api("session.list", params={"limit": limit, "order": "desc"}, timeout=6)
        return [self._session(item) for item in (payload.get("data") or [])]

    def create_session(self, directory: str, title: str = "") -> Session:
        body: dict = {"location": {"directory": directory}}
        if title:
            body["title"] = title
        payload = self._api("session.create", data=body, timeout=10)
        data = payload.get("data") or {}
        if not data.get("id"):
            raise AdapterError(f"session.create returned no id: {payload}")
        return self._session(data)

    def get_session(self, session_id: str) -> Session:
        payload = self._api("GET", f"/api/session/{session_id}", timeout=5)
        return self._session(payload.get("data") or {})

    def active_sessions(self) -> list[Session]:
        payload = self._api("session.active", timeout=5)
        data = payload.get("data") or {}
        items = data.values() if isinstance(data, dict) else data
        return [self._session(item) for item in items if isinstance(item, dict) and item.get("id")]

    def interrupt(self, session_id: str) -> None:
        self._api("POST", f"/api/session/{session_id}/interrupt", timeout=5)

    def default_model(self) -> dict | None:
        payload = self._api("model.default", timeout=5)
        data = payload.get("data") or {}
        if data.get("providerID") and data.get("id"):
            return {"providerID": data["providerID"], "id": data["id"]}
        return None

    def generate(self, prompt: str, model: dict | None = None) -> str:
        body: dict = {"prompt": prompt}
        chosen = model or self.default_model()
        if chosen:
            body["model"] = chosen
        payload = self._api("experimental.generate.text", data=body, timeout=90)
        return ((payload.get("data") or {}).get("text") or "").strip()

    def pending_permissions(self) -> list[dict]:
        found: dict[str, dict] = {}
        try:
            payload = self._api("permission.request.list", timeout=5)
            for item in payload.get("data") or []:
                if item.get("id"):
                    found[item["id"]] = item
        except AdapterError:
            pass
        try:
            for session in self.active_sessions():
                try:
                    payload = self._api("GET", f"/api/session/{session.id}/permission", timeout=5)
                except AdapterError:
                    continue
                for item in payload.get("data") or []:
                    if item.get("id"):
                        found[item["id"]] = item
        except AdapterError:
            pass
        return list(found.values())

    def session_permissions(self, session_id: str) -> list[dict]:
        payload = self._api("GET", f"/api/session/{session_id}/permission", timeout=5)
        return list(payload.get("data") or [])

    def reply_permission(self, session_id: str, request_id: str, decision: str, message: str = "") -> None:
        if decision not in {"once", "always", "reject"}:
            raise AdapterError(f"invalid permission decision: {decision}")
        body: dict = {"decision": decision}
        if message:
            body["message"] = message
        self._api("POST", f"/api/session/{session_id}/permission/{request_id}/reply", data=body, timeout=5)

    def pending_forms(self, session_id: str) -> list[dict]:
        payload = self._api("GET", f"/api/session/{session_id}/form", timeout=5)
        return list(payload.get("data") or [])

    def synthetic(
        self,
        session_id: str,
        text: str,
        description: str = "",
        resume: bool = True,
        dedupe_id: str | None = None,
    ) -> dict:
        body: dict = {"text": text, "resume": resume}
        if description:
            body["description"] = description
        if dedupe_id:
            body["id"] = dedupe_id
        return self._api("POST", f"/api/session/{session_id}/synthetic", data=body, timeout=10)

    def task_argv(self, session: Session, task: str) -> list[str]:
        return [self.bin, "run", "--session", session.id, "--", task]

    def transcript_argv(self, session: Session) -> list[str]:
        return [self.bin, "--session", session.id, session.directory or config.default_dir()]

    @staticmethod
    def _session(item: dict) -> Session:
        times = item.get("time") or {}
        busy = times.get("busy")
        idle = times.get("idle")
        running = bool(busy) and (not idle or busy > idle)
        return Session(
            id=item.get("id", ""),
            title=item.get("title", "") or "",
            directory=(item.get("location") or {}).get("directory", "") or "",
            running=running,
            outcome=item.get("outcome", "") or "",
            updated=int(times.get("updated") or times.get("created") or 0),
        )
