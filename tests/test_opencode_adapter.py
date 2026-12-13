"""OpenCode adapter tests against a fake `opencode` executable."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from waycast.adapters.base import AdapterError
from waycast.adapters.opencode import OpenCodeAdapter

SCRIPT = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if os.environ.get("FAKE_MODE") == "error":
    sys.stderr.write("boom\\n")
    sys.exit(1)
if "session.list" in args:
    print(json.dumps({"data": [{"id": "ses_x", "title": "Listed", "location": {"directory": "/home/u"}, "time": {"busy": 2, "idle": 5}, "outcome": "succeeded"}]}))
elif "session.create" in args:
    print(json.dumps({"data": {"id": "ses_new", "title": "Created", "location": {"directory": "/home/u"}, "time": {"created": 1}}}))
elif "session.active" in args:
    print(json.dumps({"data": {"ses_x": {"id": "ses_x", "title": "Running", "location": {"directory": "/home/u"}, "time": {"busy": 9}}}}))
elif "permission.request.list" in args:
    print(json.dumps({"location": {"directory": "/home/u"}, "data": [{"id": "per_1", "sessionID": "ses_x", "action": "shell", "resources": ["/tmp/x"]}]}))
elif "experimental.generate.text" in args:
    print(json.dumps({"data": {"text": "pong"}}))
elif "model.default" in args:
    print(json.dumps({"data": {"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}}))
elif "permission" in " ".join(args) and "reply" in " ".join(args):
    pass
elif "/synthetic" in " ".join(args):
    print(json.dumps({"data": {}}))
elif "server.info" in args:
    print(json.dumps({"version": "2.5.1"}))
else:
    print("{}")
"""


class OpenCodeAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.script = Path(self.tmp.name) / "opencode"
        self.script.write_text(SCRIPT, encoding="utf-8")
        self.script.chmod(self.script.stat().st_mode | stat.S_IEXEC)
        self.adapter = OpenCodeAdapter(binary=str(self.script))

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_sessions(self):
        sessions = self.adapter.list_sessions(5)
        self.assertEqual(sessions[0].id, "ses_x")
        self.assertFalse(sessions[0].running)
        self.assertEqual(sessions[0].directory, "/home/u")

    def test_active_sessions_running(self):
        sessions = self.adapter.active_sessions()
        self.assertEqual(sessions[0].id, "ses_x")
        self.assertTrue(sessions[0].running)

    def test_create_session(self):
        session = self.adapter.create_session("/home/u", "Created")
        self.assertEqual(session.id, "ses_new")
        self.assertEqual(session.directory, "/home/u")

    def test_error_raises(self):
        with mock.patch.dict(os.environ, {"FAKE_MODE": "error"}):
            with self.assertRaises(AdapterError):
                self.adapter.list_sessions()

    def test_pending_permissions(self):
        permissions = self.adapter.pending_permissions()
        self.assertEqual(permissions[0]["id"], "per_1")

    def test_generate(self):
        self.assertEqual(self.adapter.generate("hi"), "pong")

    def test_default_model(self):
        self.assertEqual(
            self.adapter.default_model(), {"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}
        )

    def test_reply_permission(self):
        self.adapter.reply_permission("ses_x", "per_1", "once")

    def test_reply_permission_validation(self):
        with self.assertRaises(AdapterError):
            self.adapter.reply_permission("ses_x", "per_1", "maybe")

    def test_synthetic(self):
        self.adapter.synthetic("ses_x", "hello", description="device", resume=False)

    def test_unavailable(self):
        with mock.patch("waycast.adapters.opencode.config.which", return_value=None):
            self.assertFalse(OpenCodeAdapter().available())


if __name__ == "__main__":
    unittest.main()
