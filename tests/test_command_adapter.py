"""Generic command-template adapter tests."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from waycast.adapters import create
from waycast.adapters.command import CommandAdapter, render

TOML = """
[harness]
adapter = "command"

[command]
generate = "printf %s {prompt}"
task = "printf %s task:{prompt}"
transcript = "printf %s transcript"
timeout = 10
"""


class CommandAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = Path(self.tmp.name) / "config.toml"
        self.app.write_text(TOML, encoding="utf-8")
        self.env = mock.patch.dict(
            os.environ,
            {"WAYCAST_APP_CONFIG": str(self.app), "XDG_STATE_HOME": self.tmp.name},
        )
        self.env.start()
        self.adapter = CommandAdapter()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_available(self):
        self.assertTrue(self.adapter.available())

    def test_generate(self):
        self.assertEqual(self.adapter.generate("hi"), "hi")

    def test_create_list_get(self):
        session = self.adapter.create_session("/tmp/proj", "Title")
        self.assertTrue(session.id.startswith("cmd-"))
        self.assertEqual(self.adapter.get_session(session.id).title, "Title")
        self.assertEqual(self.adapter.list_sessions()[0].id, session.id)

    def test_task_argv(self):
        session = self.adapter.create_session("/tmp/proj")
        self.assertEqual(self.adapter.task_argv(session, "x"), ["printf", "%s", "task:x"])

    def test_synthetic_prepended_once(self):
        session = self.adapter.create_session("/tmp/proj")
        self.adapter.synthetic(session.id, "event message")
        argv = self.adapter.task_argv(session, "task")
        self.assertIn("event message", argv[-1])
        argv = self.adapter.task_argv(session, "again")
        self.assertNotIn("event message", argv[-1])

    def test_transcript_argv(self):
        session = self.adapter.create_session("/tmp/proj")
        self.assertEqual(self.adapter.transcript_argv(session), ["printf", "%s", "transcript"])

    def test_factory_selects_command(self):
        self.assertIsInstance(create("command"), CommandAdapter)

    def test_hermes_preset(self):
        with mock.patch("waycast.config.command_templates", return_value={}):
            adapter = create("hermes")
        self.assertTrue(adapter.available())
        self.assertIn("hermes chat -q", adapter.generate_template)
        self.assertIn("--continue", adapter.transcript_template)

    def test_openclaw_preset(self):
        with mock.patch("waycast.config.command_templates", return_value={}):
            adapter = create("openclaw")
        self.assertIn("openclaw agent exec", adapter.generate_template)
        self.assertIn("--cwd", adapter.task_template)

    def test_config_overrides_preset(self):
        with mock.patch(
            "waycast.config.command_templates", return_value={"generate": "custom {prompt}"}
        ):
            adapter = create("hermes")
        self.assertEqual(adapter.generate_template, "custom {prompt}")

    def test_unavailable_without_template(self):
        self.assertFalse(CommandAdapter(templates={}).available())

    def test_render_embedded_placeholder(self):
        self.assertEqual(render("tool --q={prompt}", "hello world", "/x"), ["tool", "--q=hello world"])
        self.assertEqual(render("tool {cwd}", "", "/x"), ["tool", "/x"])


if __name__ == "__main__":
    unittest.main()
