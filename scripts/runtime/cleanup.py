#!/usr/bin/env python3
"""Weekly stale cleanup. Ask before deleting open items; auto-purge old done rows."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from lib.clock import add_elapsed, elapsed, local_tz, now_local
from lib.envfile import load_dotenv
from lib.mail import TaskStore
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir
from lib.store import atomic_write_json
from lib.tgformat import header, item
from lib.tgsend import telegram_send

OPEN_STALE_DAYS = 14
NOTE_STALE_DAYS = 60
DONE_PURGE_DAYS = 60


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def cleanup_dir(profile_dir: Path) -> Path:
    path = workspace_dir(profile_dir) / "cleanup"
    path.mkdir(parents=True, exist_ok=True)
    return path


def pending_path(profile_dir: Path) -> Path:
    return cleanup_dir(profile_dir) / "pending.json"


def kept_path(profile_dir: Path) -> Path:
    return cleanup_dir(profile_dir) / "kept.json"


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        try:
            when = datetime.strptime(str(value)[:10], "%Y-%m-%d").replace(tzinfo=local_tz())
        except ValueError:
            return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=local_tz())
    return when


def latest_open_anchor(row: dict[str, Any]) -> datetime | None:
    candidates = [
        parse_dt(str(row.get("at") or "") or None),
        parse_dt(str(row.get("due") or "") or None),
        parse_dt(str(row.get("created") or "") or None),
    ]
    present = [item for item in candidates if item is not None]
    return max(present) if present else None


def note_age_anchor(path: Path) -> datetime | None:
    created = None
    try:
        text = path.read_text(encoding="utf-8")
        for raw in text.splitlines()[:40]:
            if raw.lower().startswith("created:"):
                created = parse_dt(raw.split(":", 1)[1].strip())
                break
    except OSError:
        return None
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=local_tz())
    if created and created > mtime:
        return created
    if created:
        return max(created, mtime)
    return mtime


def load_kept(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"items": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {"items": {}}
    items = data.get("items") or {}
    if not isinstance(items, dict):
        items = {}
    return {"items": items}


def save_kept(path: Path, data: dict[str, Any]) -> None:
    atomic_write_json(path, data)


def kept_suppresses(kept: dict[str, Any], key: str, now: datetime, window_days: int) -> bool:
    row = (kept.get("items") or {}).get(key)
    if not row:
        return False
    stamped = parse_dt(str(row.get("kept_at") or "") or None)
    if not stamped:
        return False
    return elapsed(now, stamped) < timedelta(days=window_days)


def parse_note_title(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
        for raw in text.splitlines():
            if raw.lower().startswith("title:"):
                return raw.split(":", 1)[1].strip() or path.stem
    except OSError:
        pass
    return path.stem


def build_candidates(profile_dir: Path, now: datetime) -> list[dict[str, Any]]:
    kept = load_kept(kept_path(profile_dir))
    store = TaskStore(workspace_dir(profile_dir) / "tasks.json")
    candidates: list[dict[str, Any]] = []
    cutoff_open = add_elapsed(now, -timedelta(days=OPEN_STALE_DAYS))
    cutoff_notes = add_elapsed(now, -timedelta(days=NOTE_STALE_DAYS))

    for row in store.list():
        if row.get("done") is True:
            continue
        anchor = latest_open_anchor(row)
        if not anchor or anchor > cutoff_open:
            continue
        key = f"task:{row.get('id')}"
        if kept_suppresses(kept, key, now, OPEN_STALE_DAYS):
            continue
        kind = "reminder" if row.get("at") else "task"
        candidates.append(
            {
                "type": kind,
                "key": key,
                "id": row.get("id"),
                "title": row.get("title") or "(untitled)",
                "anchor": anchor.isoformat(),
                "calendar_event_id": row.get("calendar_event_id"),
            }
        )

    notes_dir = workspace_dir(profile_dir) / "notes"
    if notes_dir.is_dir():
        for path in sorted(notes_dir.glob("*.md")):
            anchor = note_age_anchor(path)
            if not anchor or anchor > cutoff_notes:
                continue
            key = f"note:{path.name}"
            if kept_suppresses(kept, key, now, NOTE_STALE_DAYS):
                continue
            candidates.append(
                {
                    "type": "note",
                    "key": key,
                    "id": path.name,
                    "title": parse_note_title(path),
                    "path": str(path),
                    "anchor": anchor.isoformat(),
                }
            )
    return candidates


def format_scan_message(
    *,
    purged: int,
    candidates: list[dict[str, Any]],
) -> str:
    task_lines = []
    note_lines = []
    for index, row in enumerate(candidates, start=1):
        label = f"{index}. {row.get('title')}"
        detail = f"{row.get('type')} · last activity {str(row.get('anchor') or '')[:10]}"
        line = item(label, [detail])
        if row.get("type") == "note":
            note_lines.append(line)
        else:
            task_lines.append(line)
    parts = []
    if purged:
        parts.append(f"Auto-deleted {purged} completed item(s) older than {DONE_PURGE_DAYS} days.")
        parts.append("")
    parts.append(header("Stale tasks and reminders"))
    parts.append("\n".join(task_lines) if task_lines else item("None"))
    parts.append("")
    parts.append(header("Stale notes"))
    parts.append("\n".join(note_lines) if note_lines else item("None"))
    parts.append("")
    parts.append("Reply with what to delete (for example: delete 1, 3, keep the rest).")
    return "\n".join(parts).strip() + "\n"


def send_message(profile_dir: Path, text: str) -> None:
    env = load_dotenv(profile_dir / ".env")
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat = env.get("TELEGRAM_HOME_CHANNEL")
    if token and chat:
        telegram_send(token, chat, text, parse_mode="HTML")
        return
    out = cleanup_dir(profile_dir) / "last.txt"
    out.write_text(text, encoding="utf-8")


def cmd_scan(profile_dir: Path) -> dict[str, Any]:
    now = now_local()
    store = TaskStore(workspace_dir(profile_dir) / "tasks.json")
    stamped = store.stamp_missing_done_at(now)
    purged_rows = store.purge_done(now - timedelta(days=DONE_PURGE_DAYS))
    candidates = build_candidates(profile_dir, now)
    payload = {
        "scanned_at": now.isoformat(),
        "purged": len(purged_rows),
        "stamped_done_at": stamped,
        "candidates": candidates,
    }
    atomic_write_json(pending_path(profile_dir), payload)
    if not candidates and not purged_rows:
        return {
            "profile": resolve_profile_name(profile_dir),
            "ok": True,
            "sent": False,
            "purged": 0,
            "candidates": 0,
        }
    text = format_scan_message(purged=len(purged_rows), candidates=candidates)
    if candidates or purged_rows:
        send_message(profile_dir, text)
    return {
        "profile": resolve_profile_name(profile_dir),
        "ok": True,
        "sent": bool(candidates or purged_rows),
        "purged": len(purged_rows),
        "candidates": len(candidates),
        "pending": str(pending_path(profile_dir)),
    }


def cmd_pending(profile_dir: Path) -> dict[str, Any]:
    path = pending_path(profile_dir)
    if not path.is_file():
        return {"profile": resolve_profile_name(profile_dir), "candidates": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "profile": resolve_profile_name(profile_dir),
        "scanned_at": data.get("scanned_at"),
        "candidates": [
            {"n": index, **row}
            for index, row in enumerate(data.get("candidates") or [], start=1)
        ],
    }


def parse_number_list(raw: str | None) -> set[int]:
    if not raw:
        return set()
    out: set[int] = set()
    for part in str(raw).replace(" ", "").split(","):
        if not part:
            continue
        out.add(int(part))
    return out


def cmd_apply(
    profile_dir: Path,
    delete_raw: str,
    keep_raw: str | None,
    keep_rest: bool,
) -> dict[str, Any]:
    path = pending_path(profile_dir)
    if not path.is_file():
        die("no pending cleanup list; run scan first")
    data = json.loads(path.read_text(encoding="utf-8"))
    candidates = list(data.get("candidates") or [])
    by_n = {index: row for index, row in enumerate(candidates, start=1)}
    delete_ns = parse_number_list(delete_raw)
    keep_ns = parse_number_list(keep_raw)
    unknown = sorted(n for n in delete_ns | keep_ns if n not in by_n)
    if unknown:
        die(f"unknown numbers: {unknown}")
    if keep_rest:
        keep_ns |= set(by_n) - delete_ns
    overlap = delete_ns & keep_ns
    if overlap:
        die(f"numbers in both delete and keep: {sorted(overlap)}")

    store = TaskStore(workspace_dir(profile_dir) / "tasks.json")
    kept = load_kept(kept_path(profile_dir))
    now = now_local()
    deleted: list[dict[str, Any]] = []
    kept_rows: list[dict[str, Any]] = []
    orphan_events: list[str] = []

    for n in sorted(delete_ns):
        row = by_n[n]
        if row.get("type") == "note":
            note_path = Path(row["path"])
            if note_path.is_file():
                note_path.unlink()
            deleted.append({"n": n, **row})
        else:
            removed = store.delete(str(row.get("id")))
            if removed and removed.get("calendar_event_id"):
                orphan_events.append(str(removed.get("title") or row.get("title")))
            deleted.append({"n": n, **row})

    for n in sorted(keep_ns):
        row = by_n[n]
        kept["items"][row["key"]] = {
            "kept_at": now.isoformat(),
            "title": row.get("title"),
            "type": row.get("type"),
        }
        kept_rows.append({"n": n, **row})

    save_kept(kept_path(profile_dir), kept)
    return {
        "profile": resolve_profile_name(profile_dir),
        "deleted": deleted,
        "kept": kept_rows,
        "orphaned_calendar_titles": orphan_events,
        "note": "Calendar events are never deleted.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stale cleanup for tasks, reminders, and notes.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    sub.add_parser("pending")
    apply = sub.add_parser("apply")
    apply.add_argument("--delete", required=True)
    apply.add_argument("--keep")
    apply.add_argument("--keep-rest", action="store_true")
    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    if args.cmd == "scan":
        payload = cmd_scan(profile_dir)
    elif args.cmd == "pending":
        payload = cmd_pending(profile_dir)
    else:
        payload = cmd_apply(profile_dir, args.delete, args.keep, args.keep_rest)
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
