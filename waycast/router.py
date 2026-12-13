"""Query grammar and intent routing for the KRunner runner.

`match()` is read-only and must stay fast; `run()` performs actions. The harness
owns session state; this module only remembers the active session id.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from . import clipboard, config, events, notify, terminal
from .adapters import create
from .adapters.base import AdapterError, Session

ICON = "system-run"


@dataclass
class Result:
    match_id: str
    text: str
    subtext: str = ""
    icon: str = ICON
    type: int = 100
    relevance: float = 1.0
    actions: list[str] | None = None


class Router:
    def __init__(self, adapter=None):
        self._explicit = adapter is not None
        self.adapter = adapter or create()
        self._harness = config.harness()
        self._cache: tuple[float, list[Session]] | None = None

    def _refresh(self) -> None:
        if self._explicit:
            return
        current = config.harness()
        if current != self._harness:
            self.adapter = create(current)
            self._harness = current
            self._cache = None

    # ---- Match ---------------------------------------------------------

    def match(self, query: str) -> list[Result]:
        self._refresh()
        trig = config.trigger()
        q = query.strip()
        low = q.lower()
        tlow = trig.lower()
        if low == tlow:
            return [self._hint()]
        if not (low.startswith(tlow + " ") or low.startswith(tlow + "\t")):
            return []
        rest = q[len(trig):].strip()
        if not rest:
            return [self._hint()]
        if rest.startswith("/"):
            return self._command(rest)
        return self._task_result(rest)

    def _hint(self) -> Result:
        trig = config.trigger()
        return Result(
            ":hint:",
            f"{trig} — drive the local agent harness",
            f"Try: {trig} install ripgrep · {trig} /status · {trig} /sessions · {trig} /approvals · {trig} /events",
        )

    def _hint_result(self, text: str, subtext: str) -> Result:
        return Result(":hint:", text, subtext)

    def _task_result(self, task: str) -> list[Result]:
        active = config.load_state().get("active_session")
        sub = f"session {active}" if active else "new session"
        return [Result(f"task:{task}", f"Run: {task}", f"waycast · {sub}")]

    def _command(self, rest: str) -> list[Result]:
        head, _, arg = rest.partition(" ")
        command = head.lower()
        arg = arg.strip()
        if command == "/status":
            return self._status()
        if command == "/approvals":
            return self._approvals()
        if command == "/events":
            return self._events()
        if command == "/sessions":
            return self._sessions()
        if command == "/new":
            label = f"New session — {arg}" if arg else "New session"
            return [Result(f"new:{arg}", label, "creates a session in the active project")]
        if command == "/switch":
            if not arg:
                return [self._hint_result("Switch session", "usage: wc /switch <number|id|title>")]
            return [Result(f"switch:{arg}", f"Switch to session: {arg}")]
        if command == "/transcript":
            return [Result("transcript", "Open active transcript", "opens the OpenCode TUI (terminal)", actions=["open"])]
        if command == "/ask":
            if not arg:
                return [self._hint_result("Ask (no session)", "usage: wc /ask <question>")]
            return [Result(f"ask:{arg}", f"Ask: {arg}", "one-shot · Enter copies the answer")]
        if command == "/stop":
            return [Result("stop", "Stop active session", "interrupts the running agent")]
        return [
            self._hint_result(
                f"Unknown command {command}",
                "try /status /approvals /events /sessions /new /switch /transcript /ask /stop",
            )
        ]

    def _status(self) -> list[Result]:
        if not self.adapter.available():
            return [Result(":error:", "harness not found", "install the harness or set WAYCAST_HARNESS")]
        try:
            running = self.adapter.active_sessions()
            pending = self.adapter.pending_permissions()
        except AdapterError as error:
            return [Result(":error:", "harness not reachable", str(error)[:140])]

        results: list[Result] = []
        for session in running:
            results.append(
                Result(
                    f"switch:{session.id}",
                    f"● {session.label}",
                    f"running · {session.directory}",
                    actions=["open"],
                )
            )
        for request in pending:
            results.extend(self._permission_results(request))
        for session in running:
            try:
                forms = self.adapter.pending_forms(session.id)
            except AdapterError:
                forms = []
            for form in forms:
                title = form.get("title") or form.get("id") or "form"
                results.append(
                    Result(
                        f"switch:{session.id}",
                        f"❓ Form: {title}",
                        f"session {session.id} · answer in transcript",
                        actions=["open"],
                    )
                )
        if not results:
            results.append(self._hint_result("No sessions running", f"{config.trigger()} <task> starts one"))

        state = config.load_state()
        active = (
            state.get("active_session")
            if state.get("active_harness") in (None, config.harness())
            else None
        )
        if active and not any(session.id == active for session in running) and not pending:
            results.append(Result("transcript", f"Active: {active}", "idle · open transcript", actions=["open"]))
        return results

    def _approvals(self) -> list[Result]:
        if not self.adapter.available():
            return [Result(":error:", "harness not found", "install the harness or set WAYCAST_HARNESS")]
        try:
            pending = self.adapter.pending_permissions()
        except AdapterError as error:
            return [Result(":error:", "harness not reachable", str(error)[:140])]
        if not pending:
            return [self._hint_result("No pending approvals", "the harness is not waiting on you")]
        results: list[Result] = []
        for request in pending:
            results.extend(self._permission_results(request))
        return results

    def _events(self) -> list[Result]:
        rule_list = events.rules()
        if not rule_list:
            return [self._hint_result("No event rules", "edit ~/.config/waycast/events.toml (see README)")]
        results = []
        for rule in rule_list:
            name = rule.get("name") or rule.get("kind") or "rule"
            kind = rule.get("kind") or "any"
            needle = rule.get("match") or "—"
            results.append(Result(":hint:", f"⇢ {name}", f"kind={kind} · match={needle}"))
        return results

    def _permission_results(self, request: dict) -> list[Result]:
        session_id = request.get("sessionID", "")
        request_id = request.get("id", "")
        action = request.get("action", "action")
        resources = ", ".join(request.get("resources") or [])
        label = f"{action}: {resources}" if resources else action
        message = request.get("message", "")
        subtext = f"session {session_id}" + (f" · {message}" if message else "")
        return [
            Result(
                f"perm:once:{session_id}:{request_id}",
                f"✓ Approve {label}",
                subtext,
                icon="dialog-ok",
                actions=["approve_always"],
            ),
            Result(
                f"perm:reject:{session_id}:{request_id}",
                f"✗ Deny {label}",
                subtext,
                icon="dialog-cancel",
            ),
        ]

    def _sessions(self) -> list[Result]:
        sessions = self._list_sessions()
        if not sessions:
            return [self._hint_result("No sessions yet", f"{config.trigger()} <task> to start one")]
        results = []
        for index, session in enumerate(sessions, 1):
            mark = "●" if session.running else "·"
            results.append(
                Result(
                    f"switch:{session.id}",
                    f"{mark} {index}. {session.label}",
                    f"{session.directory} · {session.outcome or 'idle'}",
                )
            )
        return results

    def _list_sessions(self, limit: int = 8) -> list[Session]:
        now = time.time()
        if self._cache and now - self._cache[0] < 3:
            return self._cache[1]
        try:
            sessions = self.adapter.list_sessions(limit)
        except AdapterError:
            sessions = []
        self._cache = (now, sessions)
        return sessions

    # ---- Run -----------------------------------------------------------

    def actions(self) -> list[tuple[str, str, str]]:
        return [
            ("approve_once", "Approve once", "dialog-ok"),
            ("approve_always", "Approve always", "dialog-ok-apply"),
            ("deny", "Deny", "dialog-cancel"),
            ("open", "Open transcript", "utilities-terminal"),
        ]

    def run(self, match_id: str, action_id: str = "") -> None:
        self._refresh()
        if not match_id or match_id.startswith(":"):
            return
        kind, _, value = match_id.partition(":")
        try:
            if kind == "new":
                self._run_new(value)
            elif kind == "switch":
                self._run_switch(value)
            elif kind == "task":
                self._run_task(value)
            elif kind == "ask":
                self._run_ask(value)
            elif kind == "perm":
                self._run_permission(value, action_id)
            elif kind == "transcript":
                self._run_transcript()
            elif kind == "stop":
                self._run_stop()
        except AdapterError as error:
            notify.send("waycast", str(error)[:200])

    def _set_active(self, session: Session) -> None:
        state = config.load_state()
        state["active_session"] = session.id
        state["active_harness"] = config.harness()
        state["active_dir"] = session.directory or config.default_dir()
        config.save_state(state)

    def _run_new(self, title: str) -> None:
        directory = config.load_state().get("active_dir") or config.default_dir()
        session = self.adapter.create_session(directory, title)
        self._cache = None
        self._set_active(session)
        notify.send("waycast", f"new session: {session.label}")

    def _run_switch(self, target: str) -> None:
        sessions = self._list_sessions(limit=30)
        chosen: Session | None = None
        if target.isdigit():
            index = int(target)
            if 1 <= index <= len(sessions):
                chosen = sessions[index - 1]
        if chosen is None:
            needle = target.lower()
            for session in sessions:
                if session.id == target or needle in session.label.lower():
                    chosen = session
                    break
        if chosen is None:
            raise AdapterError(f"no session matches {target}")
        self._set_active(chosen)
        notify.send("waycast", f"active: {chosen.label}")

    def _ensure_session(self) -> Session:
        state = config.load_state()
        session_id = state.get("active_session")
        if state.get("active_harness") and state.get("active_harness") != config.harness():
            session_id = None
        directory = state.get("active_dir") or config.default_dir()
        if session_id:
            try:
                return self.adapter.get_session(session_id)
            except AdapterError:
                pass
        session = self.adapter.create_session(directory)
        self._set_active(session)
        return session

    def _run_task(self, task: str) -> None:
        if not self.adapter.available():
            raise AdapterError("harness not found")
        session = self._ensure_session()
        argv = self.adapter.task_argv(session, task)
        if not terminal.launch(argv, session.directory or config.default_dir()):
            raise AdapterError("no terminal emulator found (set WAYCAST_TERMINAL)")

    def _run_ask(self, question: str) -> None:
        if not self.adapter.available():
            raise AdapterError("harness not found")
        answer = self.adapter.generate(question)
        if not answer:
            raise AdapterError("the model returned an empty answer")
        saved = None
        try:
            saved = config.state_dir() / "last-answer.md"
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_text(answer, encoding="utf-8")
        except OSError:
            saved = None
        copied = clipboard.copy(answer)
        preview = answer if len(answer) <= 180 else answer[:177] + "…"
        note = "copied to clipboard" if copied else (f"saved to {saved}" if saved else "answer ready")
        notify.send("waycast", f"{preview}\n({note})")

    def _run_permission(self, value: str, action_id: str) -> None:
        decision, _, target = value.partition(":")
        session_id, _, request_id = target.partition(":")
        if action_id == "approve_always":
            decision = "always"
        elif action_id == "approve_once":
            decision = "once"
        elif action_id == "deny":
            decision = "reject"
        elif action_id == "open":
            self._open_session_transcript(session_id)
            return
        if decision not in {"once", "always", "reject"}:
            notify.send("waycast", "use the result's actions to Approve or Deny")
            return
        self.adapter.reply_permission(session_id, request_id, decision)
        notify.send("waycast", f"permission {decision}: {request_id}")

    def _open_session_transcript(self, session_id: str) -> None:
        if not self.adapter.available():
            raise AdapterError("harness not found")
        directory = config.load_state().get("active_dir") or config.default_dir()
        try:
            session = self.adapter.get_session(session_id)
            directory = session.directory or directory
        except AdapterError:
            session = Session(id=session_id, directory=directory)
        argv = self.adapter.transcript_argv(session)
        if not terminal.launch(argv, directory):
            raise AdapterError("no terminal emulator found (set WAYCAST_TERMINAL)")

    def _run_transcript(self) -> None:
        session = self._ensure_session()
        self._open_session_transcript(session.id)

    def _run_stop(self) -> None:
        session_id = config.load_state().get("active_session")
        if not session_id:
            raise AdapterError("no active session")
        self.adapter.interrupt(session_id)
        notify.send("waycast", "interrupt sent")
