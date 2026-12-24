#!/usr/bin/env python3
"""Profile-local Google Calendar CLI. JSON out. Never invites, never deletes."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from lib.clock import check_weekday, local_tz, parse_aware, parse_day
from lib.gcal import (
    AUTH_NEEDED,
    CalendarError,
    build_service,
    create_event,
    list_events,
    mark_done,
    run_auth,
    update_event,
)
from lib.mail import MAILBOX_ALIASES, MAILBOX_BOTH, MAILBOX_CHOICES, MailboxError, normalize_mailbox
from lib.profile import resolve_profile_dir, resolve_profile_name


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def emit(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    if payload.get("error") == AUTH_NEEDED:
        return 0
    return 0


def bound_datetime(value: str, *, end: bool = False) -> str:
    text = value.strip()
    if "T" in text:
        return parse_aware(text).isoformat(timespec="seconds")
    day = datetime.combine(parse_day(text), datetime.min.time(), tzinfo=local_tz())
    if end:
        day = day + timedelta(days=1)
    return day.isoformat(timespec="seconds")


def check_event_weekday(args: argparse.Namespace) -> None:
    """--weekday fri makes the script refuse a start or all-day date that is not a Friday."""
    if not getattr(args, "weekday", None):
        return
    if args.start:
        day = parse_aware(args.start).date()
    elif args.all_day:
        day = parse_day(args.all_day)
    else:
        raise ValueError("--weekday needs --start or --all-day")
    check_weekday(day, args.weekday)


def service_or_auth(profile_dir: Path, mailbox: str):
    built = build_service(profile_dir, mailbox)
    if isinstance(built, dict) and built.get("error") == AUTH_NEEDED:
        return built
    return built


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Google Calendar. No invites, no delete.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    auth = sub.add_parser("auth")
    auth.add_argument("--mailbox", required=True, choices=MAILBOX_ALIASES)

    create = sub.add_parser("create")
    create.add_argument("--mailbox", required=True, choices=MAILBOX_ALIASES)
    create.add_argument("--title", required=True)
    create.add_argument("--start")
    create.add_argument("--end")
    create.add_argument("--all-day")
    create.add_argument("--description")
    create.add_argument("--rrule")
    create.add_argument("--weekday", help="Weekday the person named, e.g. fri. Rejects a mismatched date.")

    update = sub.add_parser("update")
    update.add_argument("--mailbox", required=True, choices=MAILBOX_ALIASES)
    update.add_argument("--event-id", required=True)
    update.add_argument("--title")
    update.add_argument("--start")
    update.add_argument("--end")
    update.add_argument("--all-day")
    update.add_argument("--description")
    update.add_argument("--rrule")
    update.add_argument("--weekday", help="Weekday the person named, e.g. fri. Rejects a mismatched date.")

    done = sub.add_parser("mark-done")
    done.add_argument("--mailbox", required=True, choices=MAILBOX_ALIASES)
    done.add_argument("--event-id", required=True)

    listing = sub.add_parser("list")
    listing.add_argument("--mailbox", required=True, choices=MAILBOX_CHOICES)
    listing.add_argument("--from", dest="start", required=True)
    listing.add_argument("--to", dest="end", required=True)

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    profile = resolve_profile_name(profile_dir)

    try:
        if args.cmd == "auth":
            return emit({"profile": profile, **run_auth(profile_dir, args.mailbox)})

        if args.cmd == "list":
            payload = list_events(
                profile_dir=profile_dir,
                mailbox=args.mailbox,
                start=bound_datetime(args.start),
                end=bound_datetime(args.end, end=True),
            )
            payload["profile"] = profile
            return emit(payload)

        if args.cmd in ("create", "update"):
            check_event_weekday(args)
        mailbox = normalize_mailbox(args.mailbox)
        service = service_or_auth(profile_dir, mailbox)
        if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
            return emit({"profile": profile, **service})

        if args.cmd == "create":
            if not args.start and not args.all_day:
                die("create needs --start or --all-day")
            created = create_event(
                service,
                title=args.title,
                start=args.start,
                end=args.end,
                all_day=args.all_day,
                description=args.description,
                rrule=args.rrule,
            )
            return emit({"profile": profile, "mailbox": mailbox, "event": created})

        if args.cmd == "update":
            updated = update_event(
                service,
                args.event_id,
                title=args.title,
                start=args.start,
                end=args.end,
                all_day=args.all_day,
                description=args.description,
                rrule=args.rrule,
            )
            return emit({"profile": profile, "mailbox": mailbox, "event": updated})

        marked = mark_done(service, args.event_id)
        return emit({"profile": profile, "mailbox": mailbox, "event": marked})
    except (CalendarError, MailboxError, ValueError) as exc:
        die(str(exc))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
