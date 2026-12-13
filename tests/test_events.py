"""Event bridge tests: rule matching, prompt formatting, session reuse."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from waycast import events
from waycast.adapters.base import AdapterError, Session

CONFIG = """
[events]
directory = "/tmp/proj"
resume = true

[[rule]]
name = "mic"
kind = "device"
match = "mic"
prompt = "Mic {device} at {directory}"

[[rule]]
name = "build"
kind = "build"
match = "failed"
prompt = "Build {status} in {directory}: {message}"
"""


class FakeAdapter:
    name = "opencode"

    def __init__(self):
        self.sessions: dict[str, Session] = {}
        self.created: list[tuple[str, str]] = []
        self.sent: list[tuple] = []

    def available(self):
        return True

    def get_session(self, session_id):
        if session_id in self.sessions:
            return self.sessions[session_id]
        raise AdapterError("not found")

    def create_session(self, directory, title=""):
        session = Session(id=f"ses_{len(self.sessions) + 1}", title=title, directory=directory)
        self.sessions[session.id] = session
        self.created.append((directory, title))
        return session

    def synthetic(self, session_id, text, description="", resume=True, dedupe_id=None):
        self.sent.append((session_id, text, description, resume))
        return {}


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "events.toml"
        self.cfg.write_text(CONFIG, encoding="utf-8")
        self.adapter = FakeAdapter()
        self.env = mock.patch.dict(
            os.environ, {"XDG_STATE_HOME": self.tmp.name, "WAYCAST_DIR": "/tmp/proj"}
        )
        self.env.start()
        self.notify = mock.patch("waycast.events.notify.send")
        self.notify.start()

    def tearDown(self):
        self.notify.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_select_rule(self):
        rule = events.select_rule(
            events.rules(self.cfg), {"kind": "device", "device": "USB Mic", "message": ""}
        )
        self.assertEqual(rule["name"], "mic")

    def test_send_matching_rule(self):
        result = events.send(
            {"kind": "device", "device": "USB Mic"}, adapter=self.adapter, path=self.cfg
        )
        self.assertTrue(result["sent"])
        self.assertEqual(result["session"], "ses_1")
        self.assertEqual(self.adapter.created, [("/tmp/proj", "waycast events")])
        self.assertEqual(self.adapter.sent[0][1], "Mic USB Mic at /tmp/proj")
        self.assertTrue(self.adapter.sent[0][3])

    def test_send_reuses_event_session(self):
        events.send({"kind": "device", "device": "USB Mic"}, adapter=self.adapter, path=self.cfg)
        events.send({"kind": "device", "device": "USB Mic"}, adapter=self.adapter, path=self.cfg)
        self.assertEqual(len(self.adapter.created), 1)
        self.assertEqual(len(self.adapter.sent), 2)

    def test_no_match(self):
        result = events.send(
            {"kind": "network", "message": "wifi"}, adapter=self.adapter, path=self.cfg
        )
        self.assertFalse(result["sent"])
        self.assertEqual(result["reason"], "no rule matched")

    def test_raw(self):
        result = events.send(
            {"kind": "x", "message": "hello"}, adapter=self.adapter, path=self.cfg, raw=True
        )
        self.assertTrue(result["sent"])
        self.assertEqual(self.adapter.sent[0][1], "hello")

    def test_dry_run(self):
        result = events.send(
            {"kind": "device", "device": "USB Mic"},
            adapter=self.adapter,
            path=self.cfg,
            dry_run=True,
        )
        self.assertTrue(result["dry_run"])
        self.assertEqual(self.adapter.sent, [])

    def test_event_from_block(self):
        event = events.event_from_block(
            {"ACTION": "add", "SUBSYSTEM": "sound", "DEVNAME": "/dev/snd/controlC1"}
        )
        self.assertEqual(event["device"], "/dev/snd/controlC1")
        self.assertIsNone(events.event_from_block({"ACTION": "remove", "DEVNAME": "/dev/x"}))


if __name__ == "__main__":
    unittest.main()
