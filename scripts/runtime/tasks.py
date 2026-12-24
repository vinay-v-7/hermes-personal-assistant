#!/usr/bin/env python3
"""Profile-local tasks CLI. JSON out. Never edit tasks.json by hand."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.clock import (
    check_weekday,
    describe,
    describe_day,
    now_payload,
    day_of,
    parse_aware,
    parse_day,
    reject_past,
    reject_past_day,
)
from lib.mail import PRIORITY_CHOICES, SCOPES, TaskStore
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def store_for(profile_dir: Path) -> TaskStore:
    return TaskStore(workspace_dir(profile_dir) / "tasks.json")


def cmd_now() -> dict[str, Any]:
    return now_payload()


def parse_at_arg(value: str | None, *, now: datetime | None = None) -> str | None:
    if not value:
        return None
    dt = reject_past(parse_aware(value), now=now)
    return dt.isoformat(timespec="seconds")


def parse_due_arg(value: str | None, *, now: datetime | None = None) -> str | None:
    if not value:
        return None
    return reject_past_day(parse_day(value), now=now).isoformat()


def check_dates(due: str | None, at: str | None, weekday: str | None) -> None:
    """Due and at must name the same day, and that day must be the weekday the model meant."""
    at_day = parse_aware(at).date() if at else None
    due_day = parse_day(due) if due else None
    if at_day and due_day and at_day != due_day:
        raise ValueError(
            f"--due {describe_day(due_day)} and --at {describe_day(at_day)} are different days"
        )
    day = at_day or due_day
    if weekday:
        if day is None:
            raise ValueError("--weekday needs --due or --at")
        check_weekday(day, weekday)


def dates_described(row: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    if row.get("at"):
        try:
            out["at_described"] = describe(parse_aware(str(row["at"])))
        except ValueError:
            pass
    if row.get("due"):
        try:
            out["due_described"] = describe_day(parse_day(str(row["due"])))
        except ValueError:
            pass
    return out


def cmd_add(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    try:
        at = parse_at_arg(args.at)
        due = parse_due_arg(args.due)
        check_dates(due, at, getattr(args, "weekday", None))
    except ValueError as exc:
        die(str(exc))
    store = store_for(profile_dir)
    row = store.add_manual(
        title=args.title,
        scope=args.scope,
        due=due,
        at=at,
        priority=args.priority,
    )
    if getattr(args, "remind", False) and at:
        from lib import reminders

        ref = reminders.set_reminder(
            profile_dir,
            resolve_profile_name(profile_dir),
            key=f"task-{row['id']}",
            title=row["title"],
            at_iso=at,
            text=row["title"],
        )
        row = store.update(row["id"], reminder=ref) or row
    payload: dict[str, Any] = {"task": row, "profile": resolve_profile_name(profile_dir)}
    payload.update(dates_described(row))
    return payload


def cmd_list(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    rows = store_for(profile_dir).list()
    if args.open:
        rows = [row for row in rows if row.get("done") is not True]
    if args.date:
        try:
            day = parse_day(args.date).isoformat()
        except ValueError as exc:
            die(str(exc))
        rows = [
            row
            for row in rows
            if row.get("due") == day or day_of(row.get("at")) == day
        ]
    rows = [{**row, **dates_described(row)} for row in rows]
    return {"profile": resolve_profile_name(profile_dir), "tasks": rows}


def cmd_find(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    rows = store_for(profile_dir).find(args.text)
    return {"profile": resolve_profile_name(profile_dir), "tasks": rows}


def cmd_done(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    store = store_for(profile_dir)
    current = store.get(args.id)
    if current is None:
        die(f"task not found: {args.id}")
    from lib import reminders

    reminders.clear_reminder(profile_dir, current.get("reminder"))
    row = store.mark_done(args.id)
    if row is None:
        die(f"task not found: {args.id}")
    payload: dict[str, Any] = {
        "profile": resolve_profile_name(profile_dir),
        "task": row,
        "done": True,
    }
    if row.get("shared_id"):
        from handoff import sync_done

        payload["handoff"] = sync_done(
            row,
            from_profile=resolve_profile_name(profile_dir),
        )
    return payload


def cmd_update(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    try:
        if args.due is not None:
            fields["due"] = parse_due_arg(args.due)
        if args.at is not None:
            fields["at"] = parse_at_arg(args.at)
        check_dates(fields.get("due"), fields.get("at"), getattr(args, "weekday", None))
    except ValueError as exc:
        die(str(exc))
    store = store_for(profile_dir)
    current = store.get(args.id)
    if current is None:
        die(f"task not found: {args.id}")
    if fields.get("at") and "due" not in fields:
        # Moving a reminder to another day must move its due date too, or briefs show two days.
        if current.get("due"):
            fields["due"] = day_of(fields["at"])
    if args.title is not None:
        fields["title"] = args.title
    if args.reminder is not None:
        fields["reminder"] = args.reminder
    if args.calendar_event_id is not None:
        fields["calendar_event_id"] = args.calendar_event_id
    if not fields:
        die("update needs at least one field")
    row = store.update(args.id, **fields)
    if row is None:
        die(f"task not found: {args.id}")
    if "at" in fields and fields["at"]:
        from lib import reminders

        if reminders.is_outbox(row.get("reminder")) or getattr(args, "remind", False):
            key = (
                reminders.outbox_key(str(row["reminder"]))
                if reminders.is_outbox(row.get("reminder"))
                else f"task-{row['id']}"
            )
            ref = reminders.set_reminder(
                profile_dir,
                resolve_profile_name(profile_dir),
                key=key,
                title=str(row.get("title") or "Reminder"),
                at_iso=str(fields["at"]),
                text=str(row.get("title") or "Reminder"),
            )
            row = store.update(row["id"], reminder=ref) or row
    payload: dict[str, Any] = {"profile": resolve_profile_name(profile_dir), "task": row}
    payload.update(dates_described(row))
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile-local tasks. JSON out.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("now")

    add = sub.add_parser("add")
    add.add_argument("--title", required=True)
    add.add_argument("--scope", required=True, choices=SCOPES)
    add.add_argument("--due")
    add.add_argument("--at")
    add.add_argument("--priority", default="normal", choices=PRIORITY_CHOICES)
    add.add_argument("--weekday", help="Weekday the person named, e.g. fri. Rejects a mismatched date.")
    add.add_argument(
        "--remind",
        action="store_true",
        help="Queue a cron-outbox reminder when --at is set.",
    )

    listing = sub.add_parser("list")
    listing.add_argument("--open", action="store_true")
    listing.add_argument("--date")

    find = sub.add_parser("find")
    find.add_argument("--text", required=True)

    done = sub.add_parser("done")
    done.add_argument("--id", required=True)

    update = sub.add_parser("update")
    update.add_argument("--id", required=True)
    update.add_argument("--due")
    update.add_argument("--at")
    update.add_argument("--weekday", help="Weekday the person named, e.g. fri. Rejects a mismatched date.")
    update.add_argument("--title")
    update.add_argument("--reminder")
    update.add_argument("--calendar-event-id")

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))

    if args.cmd == "now":
        payload = cmd_now()
    elif args.cmd == "add":
        payload = cmd_add(profile_dir, args)
    elif args.cmd == "list":
        payload = cmd_list(profile_dir, args)
    elif args.cmd == "find":
        payload = cmd_find(profile_dir, args)
    elif args.cmd == "done":
        payload = cmd_done(profile_dir, args)
    else:
        payload = cmd_update(profile_dir, args)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
