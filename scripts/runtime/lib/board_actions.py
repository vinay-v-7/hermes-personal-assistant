"""Single service layer for the visual board. The HTTP server calls only this module."""

from __future__ import annotations

import json
import os
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

from . import lists_store, notes_store, reminders, settings, shared_store, timetable_store
from .clock import (
    day_of,
    local_at,
    now_local,
    now_payload,
    parse_aware,
    parse_day,
    reject_past,
    reject_past_day,
    to_local,
    week_bounds,
)
from .gcal import (
    AUTH_NEEDED,
    build_service,
    create_event,
    list_events,
    mark_cancelled,
    mark_done,
    update_event,
)
from .mail import PRIORITY_CHOICES, SCOPES, TaskStore
from .profile import display_name, resolve_profile_name, workspace_dir

_CAL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CAL_TTL = 120.0


def _task_store(profile_dir: Path) -> TaskStore:
    return TaskStore(workspace_dir(profile_dir) / "tasks.json")


def _clear_cal_cache(profile: str | None = None) -> None:
    if profile is None:
        _CAL_CACHE.clear()
        return
    for key in list(_CAL_CACHE):
        if key.startswith(f"{profile}:"):
            _CAL_CACHE.pop(key, None)


def _maybe_calendar_for_task(
    profile_dir: Path,
    row: dict[str, Any],
) -> dict[str, Any] | None:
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


def add_task(
    profile_dir: Path,
    *,
    title: str,
    scope: str,
    due: str | None = None,
    at: str | None = None,
    date_s: str | None = None,
    time_s: str | None = None,
    priority: str = "normal",
) -> dict[str, Any]:
    if scope not in SCOPES:
        raise ValueError("scope must be personal or professional")
    if priority not in PRIORITY_CHOICES:
        raise ValueError("priority must be high or normal")
    if date_s and time_s and not at:
        at = reject_past(local_at(date_s, time_s)).isoformat(timespec="seconds")
        due = due or parse_day(date_s).isoformat()
    elif date_s and not due and not at:
        due = reject_past_day(parse_day(date_s)).isoformat()
    if at:
        at = reject_past(parse_aware(at)).isoformat(timespec="seconds")
        due = due or day_of(at)
    if due:
        due = reject_past_day(parse_day(due)).isoformat()
    store = _task_store(profile_dir)
    row = store.add_manual(title=title, scope=scope, due=due, at=at, priority=priority)
    warning = None
    cal = _maybe_calendar_for_task(profile_dir, row)
    if isinstance(cal, dict) and cal.get("error") == AUTH_NEEDED:
        return cal
    if isinstance(cal, dict) and cal.get("event"):
        event_id = cal["event"].get("id")
        row = store.update(row["id"], calendar_event_id=event_id) or row
    if at:
        ref = reminders.set_reminder(
            profile_dir,
            resolve_profile_name(profile_dir),
            key=f"task-{row['id']}",
            title=row["title"],
            at_iso=at,
            text=row["title"],
        )
        row = store.update(row["id"], reminder=ref) or row
    _clear_cal_cache(resolve_profile_name(profile_dir))
    out: dict[str, Any] = {"task": row}
    if warning:
        out["warning"] = warning
    return out


def edit_task(profile_dir: Path, task_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    store = _task_store(profile_dir)
    current = store.get(task_id)
    if current is None:
        raise KeyError(task_id)
    patch: dict[str, Any] = {}
    warning = None
    if "title" in fields and fields["title"] is not None:
        patch["title"] = fields["title"]
    if "priority" in fields and fields["priority"] is not None:
        patch["priority"] = fields["priority"]
    if "scope" in fields and fields["scope"] is not None:
        patch["scope"] = fields["scope"]

    date_s = fields.get("date")
    time_s = fields.get("time")
    if date_s and time_s:
        at = reject_past(local_at(str(date_s), str(time_s))).isoformat(timespec="seconds")
        patch["at"] = at
        patch["due"] = day_of(at)
    elif "at" in fields and fields["at"] is not None:
        at = reject_past(parse_aware(str(fields["at"]))).isoformat(timespec="seconds")
        patch["at"] = at
        patch["due"] = day_of(at)
    elif date_s and not time_s:
        patch["due"] = reject_past_day(parse_day(str(date_s))).isoformat()
    elif "due" in fields and fields["due"] is not None:
        patch["due"] = reject_past_day(parse_day(str(fields["due"]))).isoformat()

    row = store.update(task_id, **patch)
    if row is None:
        raise KeyError(task_id)

    event_id = row.get("calendar_event_id")
    if event_id and ("at" in patch or "due" in patch or "title" in patch):
        scope = row.get("scope") or "personal"
        service = build_service(profile_dir, scope)
        if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
            return service
        kwargs: dict[str, Any] = {}
        if "title" in patch:
            kwargs["title"] = row["title"]
        if row.get("at"):
            kwargs["start"] = row["at"]
        elif row.get("due"):
            kwargs["all_day"] = row["due"]
        if kwargs:
            update_event(service, event_id, **kwargs)

    if "at" in patch and patch["at"]:
        if reminders.is_outbox(row.get("reminder")):
            ref = reminders.set_reminder(
                profile_dir,
                resolve_profile_name(profile_dir),
                key=reminders.outbox_key(str(row["reminder"])),
                title=str(row.get("title") or "Reminder"),
                at_iso=str(patch["at"]),
                text=str(row.get("title") or "Reminder"),
            )
            row = store.update(task_id, reminder=ref) or row
        elif row.get("reminder"):
            warning = "old reminder still fires at the old time; ask the bot"
        else:
            ref = reminders.set_reminder(
                profile_dir,
                resolve_profile_name(profile_dir),
                key=f"task-{task_id}",
                title=str(row.get("title") or "Reminder"),
                at_iso=str(patch["at"]),
                text=str(row.get("title") or "Reminder"),
            )
            row = store.update(task_id, reminder=ref) or row

    _clear_cal_cache(resolve_profile_name(profile_dir))
    out: dict[str, Any] = {"task": row}
    if warning:
        out["warning"] = warning
    return out


def done_task(profile_dir: Path, task_id: str) -> dict[str, Any]:
    store = _task_store(profile_dir)
    current = store.get(task_id)
    if current is None:
        raise KeyError(task_id)
    reminders.clear_reminder(profile_dir, current.get("reminder"))
    if current.get("calendar_event_id"):
        scope = current.get("scope") or "personal"
        service = build_service(profile_dir, scope)
        if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
            return service
        try:
            mark_done(service, current["calendar_event_id"])
        except Exception:
            pass
    row = store.mark_done(task_id)
    if row is None:
        raise KeyError(task_id)
    payload: dict[str, Any] = {"task": row, "done": True}
    if row.get("shared_id"):
        from handoff import sync_done

        payload["handoff"] = sync_done(
            row,
            from_profile=resolve_profile_name(profile_dir),
        )
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return payload


def delete_task(profile_dir: Path, task_id: str, *, confirm: bool = False) -> dict[str, Any]:
    if not confirm:
        raise ValueError("confirm required")
    store = _task_store(profile_dir)
    current = store.get(task_id)
    if current is None:
        raise KeyError(task_id)
    reminders.clear_reminder(profile_dir, current.get("reminder"))
    if current.get("calendar_event_id"):
        scope = current.get("scope") or "personal"
        service = build_service(profile_dir, scope)
        if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
            return service
        try:
            mark_cancelled(service, current["calendar_event_id"])
        except Exception:
            pass
    removed = store.delete(task_id)
    if removed is None:
        raise KeyError(task_id)
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"task": removed, "deleted": True}


def add_block(profile_dir: Path, fields: dict[str, Any]) -> dict[str, Any]:
    date_s = str(fields.get("date") or "")
    start = str(fields.get("start") or fields.get("time") or "")
    end = str(fields.get("end") or "")
    title = str(fields.get("title") or "")
    block = timetable_store.add_block(
        profile_dir,
        date_s=date_s,
        start=start,
        end=end,
        title=title,
        notes=str(fields.get("notes") or ""),
        scope=str(fields.get("scope") or "personal"),
        repeat=str(fields.get("repeat") or "none"),
        kind=str(fields.get("kind") or "weekly"),
    )
    cal = _calendar_for_block(profile_dir, block)
    if isinstance(cal, dict) and cal.get("error") == AUTH_NEEDED:
        return cal
    if isinstance(cal, dict) and cal.get("id"):
        block = (
            timetable_store.update_block(
                profile_dir, block["id"], calendar_event_id=cal["id"]
            )
            or block
        )
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"block": block}


def _calendar_for_block(profile_dir: Path, block: dict[str, Any]) -> dict[str, Any] | None:
    scope = block.get("scope") or "personal"
    service = build_service(profile_dir, scope)
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return service
    start = local_at(str(block["date"]), str(block["start"])).isoformat(timespec="seconds")
    end = local_at(str(block["date"]), str(block["end"])).isoformat(timespec="seconds")
    rrule = "FREQ=WEEKLY" if block.get("repeat") == "weekly" else None
    created = create_event(
        service,
        title=str(block.get("title") or "Block"),
        start=start,
        end=end,
        description=str(block.get("notes") or "") or None,
        rrule=rrule,
    )
    return created


def edit_block(profile_dir: Path, block_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    block = timetable_store.update_block(profile_dir, block_id, **{
        k: fields[k]
        for k in ("date", "start", "end", "title", "notes", "scope", "repeat")
        if k in fields
    })
    if block is None:
        raise KeyError(block_id)
    if block.get("calendar_event_id"):
        scope = block.get("scope") or "personal"
        service = build_service(profile_dir, scope)
        if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
            return service
        start = local_at(str(block["date"]), str(block["start"])).isoformat(timespec="seconds")
        end = local_at(str(block["date"]), str(block["end"])).isoformat(timespec="seconds")
        update_event(
            service,
            block["calendar_event_id"],
            title=block.get("title"),
            start=start,
            end=end,
            description=block.get("notes"),
            rrule="FREQ=WEEKLY" if block.get("repeat") == "weekly" else None,
        )
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"block": block}


def delete_block(profile_dir: Path, block_id: str, *, confirm: bool = False) -> dict[str, Any]:
    if not confirm:
        raise ValueError("confirm required")
    current = timetable_store.get_block(profile_dir, block_id)
    if current is None:
        raise KeyError(block_id)
    if current.get("calendar_event_id"):
        scope = current.get("scope") or "personal"
        service = build_service(profile_dir, scope)
        if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
            return service
        try:
            mark_cancelled(service, current["calendar_event_id"])
        except Exception:
            pass
    removed = timetable_store.delete_block(profile_dir, block_id)
    if removed is None:
        raise KeyError(block_id)
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"block": removed, "deleted": True}


def list_calendar(
    profile_dir: Path,
    mailbox: str,
    start: str,
    end: str,
) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    key = f"{profile}:{mailbox}:{start}:{end}"
    cached = _CAL_CACHE.get(key)
    now = time.monotonic()
    if cached and now - cached[0] < _CAL_TTL:
        return cached[1]
    try:
        raw = list_events(profile_dir=profile_dir, mailbox=mailbox, start=start, end=end)
    except Exception:
        # Google slow or down: show the last good copy rather than failing the week.
        if cached:
            return {**cached[1], "stale": True}
        raise
    if raw.get("errors"):
        for err in raw["errors"]:
            if err.get("error") == AUTH_NEEDED:
                return err
    events = []
    for event in raw.get("events") or []:
        row = dict(event)
        organizer = event.get("organizer") or {}
        creator = event.get("creator") or {}
        row["editable"] = bool(organizer.get("self") or creator.get("self"))
        events.append(row)
    payload = {"events": events, "mailbox": mailbox}
    _CAL_CACHE[key] = (now, payload)
    return payload


def create_calendar_event(profile_dir: Path, fields: dict[str, Any]) -> dict[str, Any]:
    mailbox = str(fields.get("mailbox") or fields.get("scope") or "personal")
    if mailbox not in SCOPES:
        raise ValueError("mailbox must be personal or professional")
    service = build_service(profile_dir, mailbox)
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return service
    title = str(fields.get("title") or "Event")
    date_s = fields.get("date")
    time_s = fields.get("time")
    end_time = fields.get("end")
    all_day = fields.get("all_day")
    if all_day or (date_s and not time_s):
        day = reject_past_day(parse_day(str(all_day or date_s))).isoformat()
        created = create_event(service, title=title, all_day=day, description=fields.get("body"))
    else:
        if not date_s or not time_s:
            raise ValueError("date and time are required")
        start = reject_past(local_at(str(date_s), str(time_s))).isoformat(timespec="seconds")
        if end_time:
            end = local_at(str(date_s), str(end_time)).isoformat(timespec="seconds")
        else:
            end = None
        created = create_event(
            service,
            title=title,
            start=start,
            end=end,
            description=fields.get("body"),
        )
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"event": created, "mailbox": mailbox}


def edit_calendar_event(
    profile_dir: Path,
    mailbox: str,
    event_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    service = build_service(profile_dir, mailbox)
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return service
    from .gcal import get_event

    current = get_event(service, event_id)
    organizer = current.get("organizer") or {}
    creator = current.get("creator") or {}
    if not (organizer.get("self") or creator.get("self")):
        raise ValueError("cannot edit an event you do not own")
    kwargs: dict[str, Any] = {}
    if fields.get("title"):
        kwargs["title"] = fields["title"]
    if fields.get("body") is not None:
        kwargs["description"] = fields["body"]
    date_s = fields.get("date")
    time_s = fields.get("time")
    if date_s and time_s:
        kwargs["start"] = reject_past(local_at(str(date_s), str(time_s))).isoformat(timespec="seconds")
        if fields.get("end"):
            kwargs["end"] = local_at(str(date_s), str(fields["end"])).isoformat(timespec="seconds")
    elif date_s and not time_s:
        kwargs["all_day"] = reject_past_day(parse_day(str(date_s))).isoformat()
    updated = update_event(service, event_id, **kwargs)
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"event": updated, "mailbox": mailbox}


def done_calendar_event(profile_dir: Path, mailbox: str, event_id: str) -> dict[str, Any]:
    service = build_service(profile_dir, mailbox)
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return service
    result = mark_done(service, event_id)
    _clear_cal_cache(resolve_profile_name(profile_dir))
    return {"event": result, "mailbox": mailbox}


def add_note(profile_dir: Path, title: str, body: str = "") -> dict[str, Any]:
    return {"note": notes_store.add_note(profile_dir, title, body)}


def edit_note(profile_dir: Path, note_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    note = notes_store.update_note(
        profile_dir,
        note_id,
        title=fields.get("title"),
        body=fields.get("body"),
    )
    if note is None:
        raise KeyError(note_id)
    return {"note": note}


def delete_note(profile_dir: Path, note_id: str, *, confirm: bool = False) -> dict[str, Any]:
    if not confirm:
        raise ValueError("confirm required")
    note = notes_store.delete_note(profile_dir, note_id)
    if note is None:
        raise KeyError(note_id)
    return {"note": note, "deleted": True}


def add_list(profile_dir: Path, title: str) -> dict[str, Any]:
    return {"list": lists_store.add_list(profile_dir, title)}


def edit_list(profile_dir: Path, list_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    row = lists_store.update_list(profile_dir, list_id, title=fields.get("title"))
    if row is None:
        raise KeyError(list_id)
    return {"list": row}


def delete_list(profile_dir: Path, list_id: str, *, confirm: bool = False) -> dict[str, Any]:
    if not confirm:
        raise ValueError("confirm required")
    row = lists_store.delete_list(profile_dir, list_id)
    if row is None:
        raise KeyError(list_id)
    return {"list": row, "deleted": True}


def add_list_item(profile_dir: Path, list_id: str, text: str) -> dict[str, Any]:
    result = lists_store.add_item(profile_dir, list_id, text)
    if result is None:
        raise KeyError(list_id)
    return result


def edit_list_item(
    profile_dir: Path,
    list_id: str,
    item_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    result = lists_store.update_item(
        profile_dir,
        list_id,
        item_id,
        text=fields.get("text"),
        checked=fields.get("checked"),
    )
    if result is None:
        raise KeyError(item_id)
    return result


def delete_list_item(
    profile_dir: Path,
    list_id: str,
    item_id: str,
    *,
    confirm: bool = False,
) -> dict[str, Any]:
    if not confirm:
        raise ValueError("confirm required")
    result = lists_store.delete_item(profile_dir, list_id, item_id)
    if result is None:
        raise KeyError(item_id)
    return {**result, "deleted": True}


def add_shared(profile_dir: Path, kind: str, fields: dict[str, Any]) -> dict[str, Any]:
    me = resolve_profile_name(profile_dir)
    if fields.get("date") and fields.get("time") and not fields.get("at"):
        fields = dict(fields)
        fields["at"] = reject_past(
            local_at(str(fields["date"]), str(fields["time"]))
        ).isoformat(timespec="seconds")
    item = shared_store.add_item(kind, fields, by=me)
    from . import board_reconcile

    board_reconcile.reconcile(profile_dir)
    return {"item": item}


def edit_shared(
    profile_dir: Path,
    item_id: str,
    fields: dict[str, Any],
    version: int,
) -> dict[str, Any]:
    me = resolve_profile_name(profile_dir)
    if fields.get("date") and fields.get("time") and not fields.get("at"):
        fields = dict(fields)
        fields["at"] = reject_past(
            local_at(str(fields["date"]), str(fields["time"]))
        ).isoformat(timespec="seconds")
    item = shared_store.update_item(item_id, fields, by=me, version=version)
    from . import board_reconcile

    board_reconcile.reconcile(profile_dir)
    return {"item": item}


def done_shared(profile_dir: Path, item_id: str) -> dict[str, Any]:
    me = resolve_profile_name(profile_dir)
    item = shared_store.set_done(item_id, by=me, done=True)
    from . import board_reconcile

    board_reconcile.reconcile(profile_dir)
    return {"item": item, "done": True}


def delete_shared(profile_dir: Path, item_id: str, *, confirm: bool = False) -> dict[str, Any]:
    if not confirm:
        raise ValueError("confirm required")
    me = resolve_profile_name(profile_dir)
    item = shared_store.soft_delete(item_id, by=me)
    from . import board_reconcile

    board_reconcile.reconcile(profile_dir)
    return {"item": item, "deleted": True}


def load_brief(profile_dir: Path) -> dict[str, Any] | None:
    path = workspace_dir(profile_dir) / "digest" / "brief.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    day = str(data.get("date") or "")[:10]
    today = to_local(now_local()).date().isoformat()
    if day != today:
        return None
    return data


def state_rev(profile_dir: Path) -> str:
    import hashlib

    paths: list[Path] = [
        workspace_dir(profile_dir) / "tasks.json",
        workspace_dir(profile_dir) / "lists.json",
        workspace_dir(profile_dir) / "digest" / "brief.json",
        shared_store.board_path(),
    ]
    notes = workspace_dir(profile_dir) / "notes"
    if notes.is_dir():
        paths.extend(sorted(notes.glob("*.md")))
    timetables = workspace_dir(profile_dir) / "timetables"
    if timetables.is_dir():
        paths.extend(sorted(timetables.glob("*.json")))
    parts: list[str] = []
    for path in paths:
        try:
            parts.append(f"{path}:{path.stat().st_mtime_ns}")
        except OSError:
            parts.append(f"{path}:0")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def get_state(profile_dir: Path) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    today = to_local(now_local()).date()
    monday, sunday = week_bounds(today)
    start = monday - timedelta(days=7)
    end = sunday + timedelta(days=7)
    tasks = [t for t in _task_store(profile_dir).list() if t.get("done") is not True]
    return {
        "profile": profile,
        "name": display_name(profile),
        "today": now_payload(),
        "tasks": tasks,
        "blocks": timetable_store.blocks_in_range(profile_dir, start, end),
        "notes": notes_store.list_notes(profile_dir),
        "lists": lists_store.list_lists(profile_dir),
        "shared": shared_store.list_items(include_deleted=False),
        "brief": load_brief(profile_dir),
        "rev": state_rev(profile_dir),
        "me": profile,
        "people": [{"slug": s, "name": display_name(s)} for s in shared_store.people()],
        "timezone": settings.person(profile)["timezone"],
        "digest_time": settings.person(profile).get("digest_time", ""),
        "demo": os.environ.get("ASSISTANT_DEMO") == "1",
    }
