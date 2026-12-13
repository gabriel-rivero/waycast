"""Command line for the event bridge: send / watch / rules."""

from __future__ import annotations

import argparse
import json
import sys

from . import events


def _cmd_send(args: argparse.Namespace) -> int:
    event = {
        "kind": args.kind,
        "device": args.device,
        "directory": args.directory,
        "status": args.status,
        "message": args.message,
        "session": args.session,
    }
    if args.no_resume:
        event["resume"] = False
    try:
        result = events.send(event, raw=args.raw, dry_run=args.dry_run)
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"waycast-event: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result.get("sent") or result.get("dry_run") else 1


def _cmd_watch(args: argparse.Namespace) -> int:
    try:
        events.watch(subsystem=args.subsystem, kind=args.kind, dry_run=args.dry_run)
    except KeyboardInterrupt:
        return 130
    return 0


def _cmd_rules(_args: argparse.Namespace) -> int:
    rule_list = events.rules()
    if not rule_list:
        print(f"no rules in {events.config_path()}")
        return 0
    for rule in rule_list:
        print(
            f"{rule.get('name', 'rule')}: kind={rule.get('kind', 'any')} "
            f"match={rule.get('match', '—')} -> {rule.get('prompt', '')}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="waycast-event", description="Send system events to the agent harness.")
    sub = parser.add_subparsers(dest="command", required=True)

    send = sub.add_parser("send", help="send one event")
    send.add_argument("--kind", default="event")
    send.add_argument("--device", default="")
    send.add_argument("--directory", default="")
    send.add_argument("--status", default="")
    send.add_argument("--message", default="")
    send.add_argument("--session", default="")
    send.add_argument("--no-resume", action="store_true", help="queue without starting the agent")
    send.add_argument("--raw", action="store_true", help="skip rules, send --message verbatim")
    send.add_argument("--dry-run", action="store_true")
    send.set_defaults(func=_cmd_send)

    watch = sub.add_parser("watch", help="watch udev and forward device events")
    watch.add_argument("--subsystem", default="sound")
    watch.add_argument("--kind", default="device")
    watch.add_argument("--dry-run", action="store_true")
    watch.set_defaults(func=_cmd_watch)

    rules = sub.add_parser("rules", help="list configured rules")
    rules.set_defaults(func=_cmd_rules)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
