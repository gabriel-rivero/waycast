"""Router grammar and dispatch tests (no real harness)."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from waycast import config, router
from waycast.adapters.base import AdapterError, Session


class FakeAdapter:
    bin = "/usr/bin/opencode"

    def __init__(self):
        self.sessions = [
            Session(id="ses_1", title="Install Node", directory="/home/u", running=True, outcome="succeeded"),
            Session(id="ses_2", title="Mic fix", directory="/home/u/Docs", running=False, outcome="succeeded"),
        ]
        self.created: list[tuple[str, str]] = []
        self.interrupted = None
        self.replied: list[tuple] = []
        self.answer = "pong"

    def available(self):
        return True

    def list_sessions(self, limit=8):
        return self.sessions[:limit]

    def active_sessions(self):
        return [s for s in self.sessions if s.running]

    def create_session(self, directory, title=""):
        session = Session(id="ses_new", title=title or "New", directory=directory)
        self.created.append((directory, title))
        return session

    def get_session(self, session_id):
        for session in self.sessions:
            if session.id == session_id:
                return session
        raise AdapterError("not found")

    def interrupt(self, session_id):
        self.interrupted = session_id

    def pending_permissions(self):
        return [
            {
                "id": "per_1",
                "sessionID": "ses_1",
                "action": "shell",
                "resources": ["/tmp/x"],
                "message": "run it",
            }
        ]

    def reply_permission(self, session_id, request_id, decision, message=""):
        self.replied.append((session_id, request_id, decision))

    def pending_forms(self, session_id):
        return []

    def generate(self, prompt, model=None):
        return self.answer

    def default_model(self):
        return {"providerID": "p", "id": "m"}

    def task_argv(self, session, task):
        return ["/usr/bin/opencode", "run", "--session", session.id, "--", task]

    def transcript_argv(self, session):
        return ["/usr/bin/opencode", "--session", session.id, session.directory]


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.adapter = FakeAdapter()
        self.r = router.Router(self.adapter)
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(
            os.environ,
            {"XDG_STATE_HOME": self.tmp.name, "WAYCAST_TRIGGER": "wc", "WAYCAST_DIR": "/home/u"},
        )
        self.env.start()
        self.notify = mock.patch("waycast.router.notify.send")
        self.notify.start()

    def tearDown(self):
        self.notify.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_hint_for_bare_trigger(self):
        results = self.r.match("wc")
        self.assertEqual(results[0].match_id, ":hint:")

    def test_ignores_non_matching_prefix(self):
        self.assertEqual(self.r.match("hello there"), [])
        self.assertEqual(self.r.match("wcx install"), [])

    def test_task_result(self):
        results = self.r.match("wc install ripgrep")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].match_id, "task:install ripgrep")
        self.assertIn("new session", results[0].subtext)

    def test_sessions_list(self):
        results = self.r.match("wc /sessions")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].match_id, "switch:ses_1")
        self.assertTrue(results[0].text.startswith("● 1."))

    def test_status_running(self):
        results = self.r.match("wc /status")
        self.assertEqual(results[0].match_id, "switch:ses_1")

    def test_switch_by_index(self):
        self.r.run("switch:2")
        state = config.load_state()
        self.assertEqual(state["active_session"], "ses_2")

    def test_switch_by_title(self):
        self.r.run("switch:mic")
        self.assertEqual(config.load_state()["active_session"], "ses_2")

    def test_new_creates_and_sets_active(self):
        with mock.patch("waycast.router.notify.send"):
            self.r.run("new:My task")
        self.assertEqual(self.adapter.created, [("/home/u", "My task")])
        self.assertEqual(config.load_state()["active_session"], "ses_new")

    def test_task_launches_session_terminal(self):
        config.save_state({"active_session": "ses_1", "active_dir": "/home/u"})
        captured = {}
        with mock.patch("waycast.router.terminal.launch", side_effect=lambda argv, cwd: captured.update(argv=argv, cwd=cwd) or True):
            self.r.run("task:check build")
        self.assertEqual(captured["argv"][1:5], ["run", "--session", "ses_1", "--"])
        self.assertEqual(captured["argv"][5], "check build")

    def test_stop_interrupts_active(self):
        config.save_state({"active_session": "ses_1", "active_dir": "/home/u"})
        with mock.patch("waycast.router.notify.send"):
            self.r.run("stop:")
        self.assertEqual(self.adapter.interrupted, "ses_1")


    def test_status_includes_permission_results(self):
        results = self.r.match("wc /status")
        ids = [r.match_id for r in results]
        self.assertIn("perm:once:ses_1:per_1", ids)
        self.assertIn("perm:reject:ses_1:per_1", ids)
        approve = next(r for r in results if r.match_id == "perm:once:ses_1:per_1")
        self.assertEqual(approve.actions, ["approve_always"])

    def test_approvals_command(self):
        results = self.r.match("wc /approvals")
        self.assertEqual(len(results), 2)
        self.assertTrue(results[0].text.startswith("✓ Approve"))

    def test_run_permission_approve(self):
        self.r.run("perm:once:ses_1:per_1", "")
        self.assertEqual(self.adapter.replied[-1], ("ses_1", "per_1", "once"))

    def test_run_permission_always_action(self):
        self.r.run("perm:once:ses_1:per_1", "approve_always")
        self.assertEqual(self.adapter.replied[-1], ("ses_1", "per_1", "always"))

    def test_run_permission_deny(self):
        self.r.run("perm:reject:ses_1:per_1", "")
        self.assertEqual(self.adapter.replied[-1], ("ses_1", "per_1", "reject"))

    def test_run_ask_copies_answer(self):
        with mock.patch("waycast.router.clipboard.copy", return_value=True) as copy, mock.patch(
            "waycast.router.notify.send"
        ) as notify:
            self.r.run("ask:what is up", "")
        copy.assert_called_once_with("pong")
        notify.assert_called_once()

    def test_actions_list(self):
        ids = [action[0] for action in self.r.actions()]
        self.assertIn("approve_once", ids)
        self.assertIn("deny", ids)
        self.assertIn("open", ids)

    def test_new_invalidates_session_cache(self):
        self.r._cache = (1.0, [])
        self.r.run("new:x")
        self.assertIsNone(self.r._cache)

    def test_refreshes_adapter_when_harness_changes(self):
        fake = FakeAdapter()
        with mock.patch("waycast.router.create", return_value=fake) as factory:
            r = router.Router()
            self.assertIs(r.adapter, fake)
            with mock.patch.dict(os.environ, {"WAYCAST_HARNESS": "commandcode"}):
                r.match("wc")
            factory.assert_any_call("commandcode")


if __name__ == "__main__":
    unittest.main()
