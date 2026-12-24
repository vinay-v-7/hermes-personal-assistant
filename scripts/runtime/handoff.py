#!/usr/bin/env python3
"""Cross-profile task, reminder and message drop box. Sender never reads the other .env."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from lib.clock import (
    check_weekday,
    describe,
    describe_day,
    now_local,
    parse_aware,
    parse_day,
    reject_past,
    reject_past_day,
)
from lib.cron_reminder import queue_reminder, schedule_reminder_cron
from lib.envfile import load_dotenv
from lib.gcal import AUTH_NEEDED, build_service, create_event, mark_done
from lib.lockfile import LockBusy
from lib.mail import SCOPES, SOURCE_HANDOFF, TaskStore
from lib import notes_store, settings
from lib.overflow_core import hermes_home
from lib.profile import display_name, resolve_profile_dir, resolve_profile_name, workspace_dir
from lib.store import locked
from lib.tgsend import telegram_send

KINDS = ("task", "reminder")
MODES = ("assigned", "shared")
MESSAGE_CAP = 2000


class HandoffError(ValueError):
    pass


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def inbox_path(profile: str) -> Path:
    folder = hermes_home() / "handoff"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"inbox-{profile}.jsonl"


def inbox_lock(profile: str) -> Path:
    return hermes_home() / "handoff" / f"inbox-{profile}.jsonl.lock"


def append_record(profile: str, record: dict[str, Any]) -> dict[str, Any]:
    path = inbox_path(profile)
    line = json.dumps(record, ensure_ascii=False)
    with locked(inbox_lock(profile)):
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return record


def read_inbox(profile: str) -> list[dict[str, Any]]:
    path = inbox_path(profile)
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def clear_consumed(profile: str, consumed_ids: set[str]) -> None:
    path = inbox_path(profile)
    if not path.is_file() or not consumed_ids:
        return
    with locked(inbox_lock(profile)):
        kept: list[str] = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            row = json.loads(line)
            if row.get("id") in consumed_ids:
                continue
            kept.append(json.dumps(row, ensure_ascii=False))
        path.write_text(("\n".join(kept) + ("\n" if kept else "")), encoding="utf-8")


def recipient_script(profile: str) -> Path:
    return hermes_home() / "profiles" / profile / "scripts" / "handoff.py"


def run_ingest(profile: str) -> dict[str, Any]:
    script = recipient_script(profile)
    if not script.is_file():
        raise HandoffError(f"recipient script missing: {script}")
    result = subprocess.run(
        [sys.executable, str(script), "ingest"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip()
        raise HandoffError(f"ingest failed for {profile}: {err}")
    text = (result.stdout or "").strip()
    return json.loads(text) if text else {"ok": True}


def task_store(profile_dir: Path) -> TaskStore:
    return TaskStore(workspace_dir(profile_dir) / "tasks.json")


def already_has_shared(store: TaskStore, shared_id: str | None) -> dict[str, Any] | None:
    if not shared_id:
        return None
    for row in store.list():
        if row.get("shared_id") == shared_id:
            return row
    return None


def maybe_calendar(profile_dir: Path, row: dict[str, Any]) -> dict[str, Any] | None:
    scope = row.get("scope") or row.get("mailbox")
    if not scope:
        return None
    when = row.get("at")
    due = row.get("due")
    if not when and not due:
        return None
    service = build_service(profile_dir, scope)
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return service
    if when:
        created = create_event(service, title=row["title"], start=when)
    else:
        created = create_event(service, title=row["title"], all_day=due)
    return {"mailbox": scope, "event": created}


def notify_self(profile_dir: Path, text: str) -> None:
    env = load_dotenv(profile_dir / ".env")
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat = env.get("TELEGRAM_HOME_CHANNEL")
    if token and chat:
        telegram_send(token, chat, text)


def cmd_send(from_profile: str, args: argparse.Namespace) -> dict[str, Any]:
    if args.to not in settings.slugs():
        die("to must be one of " + ", ".join(settings.slugs()))
    if args.to == from_profile:
        die("cannot hand off to yourself")
    try:
        at_dt = reject_past(parse_aware(args.at)) if args.at else None
        due_day = reject_past_day(parse_day(args.due)) if args.due else None
        if at_dt and due_day and at_dt.date() != due_day:
            raise ValueError(
                f"--due {describe_day(due_day)} and --at {describe_day(at_dt)} are different days"
            )
        if getattr(args, "weekday", None):
            day = at_dt.date() if at_dt else due_day
            if day is None:
                raise ValueError("--weekday needs --due or --at")
            check_weekday(day, args.weekday)
    except ValueError as exc:
        die(str(exc))
    args.at = at_dt.isoformat(timespec="seconds") if at_dt else None
    args.due = due_day.isoformat() if due_day else None
    shared_id = uuid.uuid4().hex
    record = {
        "id": uuid.uuid4().hex[:12],
        "action": "upsert",
        "kind": args.kind,
        "mode": args.mode,
        "title": args.title,
        "due": args.due,
        "at": args.at,
        "scope": args.scope,
        "shared_id": shared_id,
        "from": from_profile,
        "queued_at": now_local().isoformat(timespec="seconds"),
    }
    append_record(args.to, record)
    if args.mode == "shared":
        profile_dir = resolve_profile_dir(Path(__file__))
        task_store(profile_dir).add_manual(
            title=args.title,
            scope=args.scope,
            due=args.due,
            at=args.at,
            source=SOURCE_HANDOFF,
            shared_id=shared_id,
            from_profile=from_profile,
        )
    ingest = run_ingest(args.to)
    return {
        "delivered": True,
        "to": args.to,
        "to_name": display_name(args.to),
        "shared_id": shared_id,
        "ingest": ingest,
    }


def _message_note_title(text: str, title: str | None, sender: str) -> str:
    custom = (title or "").strip()
    if custom:
        bit = custom
    else:
        words = text.split()
        bit = " ".join(words[:8]) if words else "message"
        if len(words) > 8:
            bit = bit.rstrip(".,;:") + "…"
    return f"From {sender}: {bit}"


def cmd_message(from_profile: str, args: argparse.Namespace) -> dict[str, Any]:
    if args.to not in settings.slugs():
        die("to must be one of " + ", ".join(settings.slugs()))
    if args.to == from_profile:
        die("cannot hand off to yourself")
    text = (args.text or "").strip()
    if not text:
        die("text is required")
    if len(text) > MESSAGE_CAP:
        die(f"text capped at {MESSAGE_CAP} characters")
    save_note = bool(getattr(args, "save_note", False))
    title = (getattr(args, "title", None) or "").strip() or None
    record = {
        "id": uuid.uuid4().hex[:12],
        "action": "message",
        "text": text,
        "title": title,
        "save_note": save_note,
        "from": from_profile,
        "queued_at": now_local().isoformat(timespec="seconds"),
    }
    append_record(args.to, record)
    ingest = run_ingest(args.to)
    saved = False
    for item in ingest.get("items") or []:
        if item.get("message") and item.get("saved_as_note"):
            saved = True
            break
    return {
        "delivered": True,
        "to": args.to,
        "to_name": display_name(args.to),
        "saved_as_note": saved,
        "ingest": ingest,
    }


def ingest_message(profile_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
    sender = display_name(str(record.get("from") or ""))
    text = str(record.get("text") or "")
    # Relayed text goes straight to Telegram; never into the model as an instruction.
    notify_self(profile_dir, f"Message from {sender}:\n{text}")
    note = None
    if record.get("save_note"):
        note = notes_store.add_note(
            profile_dir,
            title=_message_note_title(text, record.get("title"), sender),
            body=text,
            tags=["message", f"from-{record.get('from') or 'unknown'}"],
        )
    return {
        "message": True,
        "saved_as_note": note is not None,
        "note": note,
    }


def cmd_ingest(profile_dir: Path) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    store = task_store(profile_dir)
    consumed: set[str] = set()
    accepted: list[dict[str, Any]] = []
    for record in read_inbox(profile):
        rec_id = str(record.get("id") or "")
        action = record.get("action") or "upsert"
        if action == "done":
            result = ingest_done(profile_dir, store, record)
            consumed.add(rec_id)
            accepted.append(result)
            continue
        if action == "message":
            result = ingest_message(profile_dir, record)
            consumed.add(rec_id)
            accepted.append(result)
            continue
        shared_id = record.get("shared_id")
        existing = already_has_shared(store, shared_id)
        if existing:
            consumed.add(rec_id)
            accepted.append({"deduped": True, "task": existing})
            continue
        row = store.add_manual(
            title=str(record.get("title") or "Task"),
            scope=str(record.get("scope") or "personal"),
            due=record.get("due"),
            at=record.get("at"),
            source=SOURCE_HANDOFF,
            shared_id=shared_id,
            from_profile=record.get("from"),
        )
        cal = maybe_calendar(profile_dir, row)
        if isinstance(cal, dict) and cal.get("event"):
            store.update(row["id"], calendar_event_id=cal["event"].get("id"))
            row["calendar_event_id"] = cal["event"].get("id")
        cron = None
        sender = display_name(str(record.get("from") or ""))
        if record.get("kind") == "reminder" and record.get("at"):
            at_dt = parse_aware(str(record["at"]))
            when = describe(at_dt)
            text = f"{sender} has sent you a reminder: {row['title']} at {when}."
            queue_reminder(profile_dir, row["title"], str(record["at"]), text)
            cron = schedule_reminder_cron(
                profile,
                at_dt,
                name=f"handoff-{row['id']}",
            )
            notify_self(profile_dir, text)
        else:
            due_note = ""
            if record.get("due"):
                try:
                    due_note = f", due {describe_day(parse_day(str(record['due'])))}"
                except ValueError:
                    due_note = f", due {record['due']}"
            notify_self(
                profile_dir,
                f"{sender} has sent you a {record.get('kind') or 'task'}: {row['title']}{due_note}.",
            )
        consumed.add(rec_id)
        accepted.append({"task": row, "calendar": cal, "cron": cron})
    clear_consumed(profile, consumed)
    return {"profile": profile, "ingested": len(accepted), "items": accepted}


def ingest_done(
    profile_dir: Path,
    store: TaskStore,
    record: dict[str, Any],
) -> dict[str, Any]:
    shared_id = record.get("shared_id")
    row = already_has_shared(store, shared_id)
    if row and row.get("done") is not True:
        store.mark_done(row["id"])
        row = store.get(row["id"]) or row
        if row.get("calendar_event_id") and (row.get("scope") or row.get("mailbox")):
            service = build_service(profile_dir, str(row.get("scope") or row.get("mailbox")))
            if not (isinstance(service, dict) and service.get("error") == AUTH_NEEDED):
                try:
                    mark_done(service, str(row["calendar_event_id"]))
                except Exception:
                    pass
        who = display_name(str(record.get("from") or ""))
        title = record.get("title") or row.get("title")
        notify_self(profile_dir, f"{who} marked '{title}' done")
    return {"done": True, "task": row}


def sync_done(row: dict[str, Any], *, from_profile: str) -> dict[str, Any]:
    other = settings.other(from_profile)
    if not other:
        return {"skipped": True}
    record = {
        "id": uuid.uuid4().hex[:12],
        "action": "done",
        "shared_id": row.get("shared_id"),
        "title": row.get("title"),
        "from": from_profile,
        "queued_at": now_local().isoformat(timespec="seconds"),
    }
    append_record(other, record)
    ingest = run_ingest(other)
    return {"delivered": True, "to": other, "ingest": ingest}


def main(argv: list[str] | None = None) -> int:
    if len(settings.slugs()) < 2:
        die("Handoff needs a second person. Run python setup_assistant.py --section people.")
    parser = argparse.ArgumentParser(
        description="Cross-profile task, reminder and message handoff."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    send = sub.add_parser("send")
    send.add_argument("--to", required=True, choices=settings.slugs())
    send.add_argument("--kind", required=True, choices=KINDS)
    send.add_argument("--mode", required=True, choices=MODES)
    send.add_argument("--title", required=True)
    send.add_argument("--due")
    send.add_argument("--at")
    send.add_argument("--weekday", help="Weekday the person named, e.g. fri. Rejects a mismatched date.")
    send.add_argument("--scope", required=True, choices=SCOPES)

    message = sub.add_parser("message")
    message.add_argument("--to", required=True, choices=settings.slugs())
    message.add_argument("--text", required=True)
    message.add_argument("--save-note", action="store_true")
    message.add_argument("--title")

    sub.add_parser("ingest")

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    profile = resolve_profile_name(profile_dir)

    try:
        if args.cmd == "send":
            payload = cmd_send(profile, args)
        elif args.cmd == "message":
            payload = cmd_message(profile, args)
        else:
            payload = cmd_ingest(profile_dir)
    except (HandoffError, LockBusy) as exc:
        die(str(exc))

    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
