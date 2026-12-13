"""Command Code adapter tests against a fake `cmd` executable."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from waycast.adapters.base import AdapterError
from waycast.adapters.commandcode import CommandCodeAdapter

SCRIPT = """#!/usr/bin/env python3
import sys
args = sys.argv[1:]
if args and args[-1] == "fail":
    sys.stderr.write("boom\\n")
    sys.exit(1)
if "-p" in args:
    print("cc:" + args[-1])
else:
    print("interactive")
"""


class CommandCodeAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.script = Path(self.tmp.name) / "cmd"
        self.script.write_text(SCRIPT, encoding="utf-8")
        self.script.chmod(self.script.stat().st_mode | stat.S_IEXEC)
        self.env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name})
        self.env.start()
        self.adapter = CommandCodeAdapter(binary=str(self.script), yolo=False, timeout=10)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_available(self):
        self.assertTrue(self.adapter.available())

    def test_generate(self):
        self.assertEqual(self.adapter.generate("hi"), "cc:hi")

    def test_generate_error(self):
        with self.assertRaises(AdapterError):
            self.adapter.generate("fail")

    def test_create_list_get(self):
        session = self.adapter.create_session("/tmp/proj", "Title")
        self.assertTrue(session.id.startswith("cc-"))
        self.assertEqual(self.adapter.get_session(session.id).title, "Title")
        self.assertEqual(self.adapter.list_sessions()[0].id, session.id)

    def test_task_argv_first_then_continue(self):
        session = self.adapter.create_session("/tmp/proj")
        first = self.adapter.task_argv(session, "one")
        self.assertIn("-p", first)
        self.assertNotIn("--continue", first)
        self.assertEqual(first[-1], "one")
        second = self.adapter.task_argv(session, "two")
        self.assertIn("--continue", second)
        self.assertEqual(second[-1], "two")

    def test_synthetic_prepended_once(self):
        session = self.adapter.create_session("/tmp/proj")
        self.adapter.synthetic(session.id, "event message")
        argv = self.adapter.task_argv(session, "task")
        self.assertIn("event message", argv[-1])
        self.assertIn("task", argv[-1])
        argv = self.adapter.task_argv(session, "again")
        self.assertNotIn("event message", argv[-1])

    def test_yolo_flag(self):
        session = self.adapter.create_session("/tmp/proj")
        adapter = CommandCodeAdapter(binary=str(self.script), yolo=True, timeout=10)
        self.assertIn("--yolo", adapter.task_argv(session, "x"))

    def test_transcript_argv(self):
        session = self.adapter.create_session("/tmp/proj")
        self.assertEqual(self.adapter.transcript_argv(session), [str(self.script)])
        self.adapter.task_argv(session, "start")
        self.assertEqual(self.adapter.transcript_argv(session), [str(self.script), "--continue"])

    def test_permissions_unsupported(self):
        self.assertEqual(self.adapter.pending_permissions(), [])
        with self.assertRaises(AdapterError):
            self.adapter.reply_permission("x", "y", "once")


if __name__ == "__main__":
    unittest.main()
