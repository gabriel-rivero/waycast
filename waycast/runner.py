#!/usr/bin/env python3
"""KRunner D-Bus runner (Plasma 6, X-Plasma-API=DBus2).

Implements org.kde.krunner1: Match / Run / Actions / Teardown.
"""

from __future__ import annotations

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dbus  # noqa: E402
import dbus.service  # noqa: E402
from dbus.mainloop.glib import DBusGMainLoop  # noqa: E402
from gi.repository import GLib  # noqa: E402

from waycast import config  # noqa: E402
from waycast.router import Router  # noqa: E402

BUS_NAME = "org.kde.waycast.runner"
OBJECT_PATH = "/waycast"
IFACE = "org.kde.krunner1"


def _result(result) -> tuple:
    values: dict = {"subtext": dbus.String(result.subtext)}
    if result.actions:
        values["actions"] = dbus.Array([dbus.String(action) for action in result.actions], signature="s")
    properties = dbus.Dictionary(values, signature="sv")
    return (
        dbus.String(result.match_id),
        dbus.String(result.text),
        dbus.String(result.icon),
        dbus.Int32(result.type),
        dbus.Double(result.relevance),
        properties,
    )


class WaycastRunner(dbus.service.Object):
    def __init__(self):
        self._bus_name = dbus.service.BusName(BUS_NAME, dbus.SessionBus())
        super().__init__(self._bus_name, OBJECT_PATH)
        self._activation_token = ""
        self.router = Router()

    @dbus.service.method(IFACE, in_signature="s", out_signature="a(sssida{sv})")
    def Match(self, query):
        try:
            return dbus.Array([_result(r) for r in self.router.match(str(query))], signature="(sssida{sv})")
        except Exception:
            config.log("Match failed:\n" + traceback.format_exc())
            return dbus.Array([], signature="(sssida{sv})")

    @dbus.service.method(IFACE, out_signature="a(sss)")
    def Actions(self):
        return dbus.Array(
            [(dbus.String(i), dbus.String(text), dbus.String(icon)) for i, text, icon in self.router.actions()],
            signature="(sss)",
        )

    @dbus.service.method(IFACE, out_signature="a{sv}")
    def Config(self):
        return dbus.Dictionary({}, signature="sv")

    @dbus.service.method(IFACE, in_signature="s", out_signature="")
    def SetActivationToken(self, token):
        self._activation_token = str(token)

    @dbus.service.method(IFACE, in_signature="ss", out_signature="")
    def Run(self, matchId, actionId):
        try:
            self.router.run(str(matchId), str(actionId))
        except Exception:
            config.log("Run failed:\n" + traceback.format_exc())

    @dbus.service.method(IFACE, in_signature="", out_signature="")
    def Teardown(self):
        return


def main() -> None:
    DBusGMainLoop(set_as_default=True)
    WaycastRunner()
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
