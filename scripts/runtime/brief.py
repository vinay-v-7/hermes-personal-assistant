#!/usr/bin/env python3
"""On-demand and scheduled day briefs. JSON metadata on stdout; Telegram for the person."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from lib.clock import add_elapsed, day_of, describe_day, describe_value, now_local, parse_aware, week_bounds
from lib.envfile import load_dotenv
from lib.gcal import describe_event, list_events
from lib.mail import TaskStore
from lib.profile import display_name, resolve_profile_dir, resolve_profile_name, workspace_dir
from lib.tgformat import esc, header, item, strip_tags
from lib.tgsend import telegram_send, telegram_send_document
from overflow import LONG_RESULT_CHARS, first_paragraph

from mailtool import cmd_check


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def priority_rank(row: dict[str, Any]) -> int:
    return 0 if str(row.get("priority") or "normal") == "high" else 1


def section(title: str, lines: list[str], *, plain: bool = False) -> str:
    if plain:
        if not lines:
            return f"{title}\n- None"
        return title + "\n" + "\n".join(f"- {line}" for line in lines)
    body = "\n".join(lines) if lines else item("None")
    return header(title) + "\n" + body


def calendar_items(profile_dir: Path, start: datetime, end: datetime, *, plain: bool = False) -> list[str]:
    payload = list_events(
        profile_dir=profile_dir,
        mailbox="both",
        start=start.isoformat(timespec="seconds"),
        end=end.isoformat(timespec="seconds"),
    )
    lines: list[str] = []
    for event in payload.get("events") or []:
        mailbox = event.get("mailbox") or "calendar"
        title = event.get("summary") or "(no title)"
        when = event.get("when") or describe_event(event)
        flag = " [conflict]" if event.get("conflict") else ""
        details = [f"{when}{flag}".strip(), str(mailbox)]
        if plain:
            lines.append(f"({mailbox}) {title} {when}{flag}".strip())
        else:
            lines.append(item(str(title), details))
    for err in payload.get("errors") or []:
        msg = f"calendar {err.get('mailbox')}: re-auth needed"
        lines.append(msg if plain else item(msg))
    return lines


def task_day(row: dict[str, Any]) -> str:
    """The local day a task belongs to: its due date, else the day of its reminder."""
    return str(row.get("due") or "") or (day_of(row.get("at")) or "")


def task_buckets(rows: list[dict[str, Any]], start: datetime, end: datetime) -> dict[str, list[dict[str, Any]]]:
    """Overdue is anything before `start`'s day. Pass today, not the start of the week."""
    day = start.strftime("%Y-%m-%d")
    open_rows = [row for row in rows if row.get("done") is not True]
    overdue: list[dict[str, Any]] = []
    today: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []
    for row in sorted(open_rows, key=lambda item: (priority_rank(item), task_day(item) or "9999")):
        when = task_day(row)
        if when and when < day:
            overdue.append(row)
        elif when == day or day_of(row.get("at")) == day:
            today.append(row)
        else:
            rest.append(row)
    return {"overdue": overdue, "today": today, "open": rest}


def format_task_details(row: dict[str, Any], *, day: str | None = None) -> list[str]:
    bits: list[str] = []
    due = row.get("due")
    at = row.get("at")
    if at:
        bits.append(describe_value(at))
    elif due:
        bits.append(f"Due {describe_value(due)}")
    else:
        bits.append("undated")
    scope = row.get("scope") or row.get("mailbox")
    if scope:
        bits.append(str(scope))
    priority = row.get("priority") or "normal"
    bits.append(str(priority))
    if day and at and day_of(at) == day:
        try:
            if parse_aware(str(at)) < now_local() and row.get("done") is not True:
                bits.append("fired, not done")
        except ValueError:
            pass
    return bits


def format_task(row: dict[str, Any], *, plain: bool = False, day: str | None = None) -> str:
    if plain:
        flag = "HIGH " if row.get("priority") == "high" else ""
        when = describe_value(row.get("at")) or describe_value(row.get("due")) or "undated"
        return f"{flag}{row.get('title')} ({when})"
    return item(str(row.get("title") or "Task"), format_task_details(row, day=day))


def recent_notes(profile_dir: Path, start: datetime, now: datetime, *, plain: bool = False) -> list[str]:
    folder = workspace_dir(profile_dir) / "notes"
    if not folder.is_dir():
        return []
    day = now.strftime("%Y-%m-%d")
    lines: list[str] = []
    for path in sorted(folder.glob("*.md"), reverse=True):
        dated = path.name.startswith(day)
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=now.tzinfo)
        if dated or mtime >= start:
            title = path.stem
            try:
                text = path.read_text(encoding="utf-8")
                for raw in text.splitlines():
                    if raw.lower().startswith("title:"):
                        title = raw.split(":", 1)[1].strip() or title
                        break
            except OSError:
                pass
            if plain:
                lines.append(f"{path.name}: {title}")
            else:
                lines.append(item(title, [day if dated else mtime.strftime("%Y-%m-%d"), path.name]))
    return lines[:20]


def needs_reply_lines(check: dict[str, Any], *, plain: bool = False) -> list[str]:
    lines: list[str] = []
    for item_row in check.get("tasks") or []:
        mailbox = item_row.get("mailbox") or ""
        title = item_row.get("title") or "Reply"
        if plain:
            lines.append(f"({mailbox}) {title}")
        else:
            lines.append(item(str(title), [str(mailbox)] if mailbox else None))
    if not lines:
        for message in check.get("messages") or []:
            if not message.get("actionable"):
                continue
            mailbox = message.get("mailbox") or ""
            subject = (message.get("untrusted") or {}).get("subject") or "(no subject)"
            if plain:
                lines.append(f"({mailbox}) {subject}")
            else:
                lines.append(item(str(subject), [str(mailbox)] if mailbox else None))
    return lines


def evening_buckets(rows: list[dict[str, Any]], day: str, now: datetime) -> dict[str, list[dict[str, Any]]]:
    open_rows = [row for row in rows if row.get("done") is not True]
    overdue = [row for row in open_rows if task_day(row) and task_day(row) < day]
    tasks_today = [
        row
        for row in open_rows
        if str(row.get("due") or "") == day and not row.get("at")
    ]
    reminders = [
        row
        for row in open_rows
        if day_of(row.get("at")) == day and row not in overdue
    ]
    overdue.sort(key=lambda row: (priority_rank(row), task_day(row)))
    tasks_today.sort(key=priority_rank)
    reminders.sort(key=lambda row: str(row.get("at") or ""))
    return {"overdue": overdue, "today": tasks_today, "reminders": reminders}


def day_label(day: str) -> str:
    try:
        return describe_day(datetime.strptime(day, "%Y-%m-%d"))
    except ValueError:
        return day


def render_evening(*, profile: str, buckets: dict[str, list[dict[str, Any]]], day: str) -> str:
    dated = esc(day_label(day))
    if not buckets["overdue"] and not buckets["today"] and not buckets["reminders"]:
        return f"{esc(profile)} · {dated}\n\nAll clear for today.\n"
    parts = [
        f"{esc(profile)} · evening check · {dated}",
        "",
        section("Overdue tasks", [format_task(row, day=day) for row in buckets["overdue"]]),
        "",
        section("Tasks due today", [format_task(row, day=day) for row in buckets["today"]]),
        "",
        section("Reminders", [format_task(row, day=day) for row in buckets["reminders"]]),
    ]
    return "\n".join(parts).strip() + "\n"


def render_brief(
    *,
    profile: str,
    kind: str,
    calendar: list[str],
    reminders: list[str],
    buckets: dict[str, list[dict[str, Any]]],
    needs_reply: list[str],
    notes: list[str],
    plain: bool = False,
    dates: str = "",
) -> str:
    heading = "This week" if kind == "week" else "Today"
    title = f"{heading} · {profile}" + (f" · {dates}" if dates else "")
    parts = [
        title if plain else esc(title),
        "",
        section("Calendar", calendar, plain=plain),
        "",
        section("Reminders", reminders, plain=plain),
        "",
        section(
            "Overdue tasks",
            [format_task(row, plain=plain) for row in buckets["overdue"]],
            plain=plain,
        ),
        "",
        section(
            "Tasks today" if kind == "full" else "Tasks this week",
            [format_task(row, plain=plain) for row in buckets["today"]],
            plain=plain,
        ),
        "",
        section(
            "Open tasks",
            [format_task(row, plain=plain) for row in buckets["open"]],
            plain=plain,
        ),
        "",
        section("Needs reply", needs_reply, plain=plain),
        "",
        section("Notes", notes, plain=plain),
    ]
    return "\n".join(parts).strip() + "\n"


def deliver_brief(profile_dir: Path, text: str, *, html: bool = True) -> str | None:
    env = load_dotenv(profile_dir / ".env")
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat = env.get("TELEGRAM_HOME_CHANNEL")
    if not token or not chat:
        out = workspace_dir(profile_dir) / "briefs" / "last.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(strip_tags(text) if html else text, encoding="utf-8")
        return str(out)
    if len(text) > LONG_RESULT_CHARS:
        dest = workspace_dir(profile_dir) / "briefs"
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / f"{now_local().strftime('%Y-%m-%d')}-brief.md"
        plain = strip_tags(text) if html else text
        path.write_text(plain, encoding="utf-8")
        from lib.docdesk_core import register_doc
        import docdesk

        meta = register_doc(
            profile_dir,
            title=f"Brief {now_local().strftime('%Y-%m-%d')}",
            kind="brief",
            text=plain,
        )
        shown = docdesk.cmd_show(profile_dir, doc_id=str(meta["id"]))
        if shown.get("sent") is False and shown.get("fallback_media"):
            telegram_send(token, chat, first_paragraph(plain), parse_mode=None)
            telegram_send_document(
                token, chat, Path(shown["fallback_media"]), caption="Day brief"
            )
        return str(path)
    telegram_send(token, chat, text, parse_mode="HTML" if html else None)
    return None


def run_brief(profile_dir: Path, kind: str) -> dict[str, Any]:
    now = now_local()
    day = now.strftime("%Y-%m-%d")
    store = TaskStore(workspace_dir(profile_dir) / "tasks.json")
    rows = store.list()

    slug = resolve_profile_name(profile_dir)
    if kind == "evening":
        buckets = evening_buckets(rows, day, now)
        text = render_evening(
            profile=display_name(slug),
            buckets=buckets,
            day=day,
        )
        saved = deliver_brief(profile_dir, text, html=True)
        return {
            "profile": slug,
            "kind": kind,
            "chars": len(text),
            "document": saved,
            "text": text,
        }

    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "week":
        start = today_start - timedelta(days=now.weekday())
        end = start + timedelta(days=7)
        monday, sunday = week_bounds(now.date())
        dates = f"{describe_day(monday)} to {describe_day(sunday)}"
    else:
        start = today_start
        end = start + timedelta(days=1)
        dates = describe_day(now)
    try:
        check = cmd_check(profile_dir, days=2, mailbox="both")
    except SystemExit as exc:
        check = {"error": f"mail check failed ({exc})", "tasks": [], "messages": []}
    buckets = task_buckets(rows, today_start, end)
    first_day = today_start.strftime("%Y-%m-%d")
    last_day = (end - timedelta(seconds=1)).strftime("%Y-%m-%d")
    reminders = [
        format_task(row, day=day)
        for row in sorted(rows, key=lambda r: str(r.get("at") or ""))
        if row.get("done") is not True
        and day_of(row.get("at"))
        and first_day <= str(day_of(row.get("at"))) <= last_day
    ]
    if kind == "week":
        week_days = {
            (start + timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(7)
        }
        buckets["today"] = [
            row
            for row in rows
            if row.get("done") is not True
            and row not in buckets["overdue"]
            and (task_day(row) in week_days or day_of(row.get("at")) in week_days)
        ]
        buckets["today"].sort(key=priority_rank)
        buckets["open"] = [
            row
            for row in rows
            if row.get("done") is not True and row not in buckets["today"] and row not in buckets["overdue"]
        ]
    text = render_brief(
        profile=display_name(slug),
        kind=kind,
        calendar=calendar_items(profile_dir, start, end),
        reminders=reminders,
        buckets=buckets,
        needs_reply=needs_reply_lines(check),
        notes=recent_notes(profile_dir, add_elapsed(now, -timedelta(hours=24)), now),
        dates=dates,
    )
    saved = deliver_brief(profile_dir, text, html=True)
    return {
        "profile": slug,
        "kind": kind,
        "chars": len(text),
        "document": saved,
        "mail_error": check.get("error"),
        "text": text,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day or week brief.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("full")
    sub.add_parser("week")
    sub.add_parser("evening")
    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    kind = {"week": "week", "evening": "evening"}.get(args.cmd, "full")
    payload = run_brief(profile_dir, kind)
    print(json.dumps({k: v for k, v in payload.items() if k != "text"}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
