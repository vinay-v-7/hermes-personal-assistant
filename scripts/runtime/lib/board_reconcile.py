"""Apply shared board items to this profile's workspace, calendar and reminders."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import reminders, shared_store
from .clock import local_at, parse_aware
from .gcal import AUTH_NEEDED, build_service, create_event, mark_cancelled, mark_done, update_event
from .profile import display_name, resolve_profile_name

# Lazy import to avoid a circular import with handoff at module load in some layouts.
def _notify_self(profile_dir: Path, text: str) -> None:
    from handoff import notify_self

    notify_self(profile_dir, text)


def _concerns_me(item: dict[str, Any], me: str) -> bool:
    assignee = item.get("assignee") or "both"
    return assignee in {me, "both"}


def _applied(item: dict[str, Any], me: str) -> int:
    per = (item.get("per_person") or {}).get(me) or {}
    return int(per.get("applied_version") or 0)


def reconcile(profile_dir: Path) -> dict[str, Any]:
    me = resolve_profile_name(profile_dir)
    applied: list[str] = []
    notices: list[str] = []
    for item in shared_store.list_items(include_deleted=True):
        item_id = str(item.get("id") or "")
        version = int(item.get("version") or 0)
        prev = _applied(item, me)
        if not _concerns_me(item, me):
            if prev > 0 and prev < version:
                _release_local(profile_dir, me, item)
                shared_store.set_per_person(
                    item_id,
                    me,
                    {"applied_version": version, "calendar_event_id": None, "reminder": None},
                )
                applied.append(item_id)
            continue
        if version <= prev:
            continue

        notice = _maybe_notice(me, item, prev)
        if notice:
            _notify_self(profile_dir, notice)
            notices.append(notice)

        patch = _apply_item(profile_dir, me, item)
        patch["applied_version"] = version
        shared_store.set_per_person(item_id, me, patch)
        applied.append(item_id)

    purged = shared_store.purge()
    return {"profile": me, "applied": applied, "notices": notices, "purged": purged}


def _maybe_notice(me: str, item: dict[str, Any], prev_applied: int) -> str | None:
    updated_by = item.get("updated_by")
    if updated_by == me:
        return None
    other = display_name(str(updated_by or ""))
    title = str(item.get("title") or "item")
    if item.get("deleted_at"):
        return f"{other} removed '{title}' from the shared board."
    if prev_applied == 0:
        assignee = item.get("assignee")
        if assignee == me:
            return f"{other} put this on the shared board for you: {title}."
        return f"{other} put this on the shared board: {title}."
    # Reassigned to me
    if item.get("assignee") == me and prev_applied > 0:
        return f"{other} assigned you on the shared board: {title}."
    return None


def _apply_item(profile_dir: Path, me: str, item: dict[str, Any]) -> dict[str, Any]:
    per = (item.get("per_person") or {}).get(me) or {}
    patch: dict[str, Any] = dict(per)
    kind = item.get("kind")
    deleted = bool(item.get("deleted_at"))
    done = bool(item.get("done"))

    if kind in {"reminder"} or (kind == "task" and item.get("at")):
        if deleted or done:
            reminders.clear_reminder(profile_dir, patch.get("reminder"))
            patch["reminder"] = None
        else:
            at = str(item.get("at") or "")
            if at:
                ref = reminders.set_reminder(
                    profile_dir,
                    me,
                    key=f"shared-{item['id']}",
                    title=str(item.get("title") or "Reminder"),
                    at_iso=at,
                    text=str(item.get("title") or "Reminder"),
                )
                patch["reminder"] = ref

    if kind in {"event", "block"} or (kind == "task" and (item.get("date") or item.get("due") or item.get("at"))):
        cal_id = patch.get("calendar_event_id")
        if deleted:
            if cal_id:
                _safe_mark(profile_dir, cal_id, cancel=True)
            patch["calendar_event_id"] = None
        elif done:
            if cal_id:
                _safe_mark(profile_dir, cal_id, cancel=False)
        else:
            new_id = _upsert_calendar_copy(profile_dir, item, cal_id)
            if new_id:
                patch["calendar_event_id"] = new_id

    return patch


def _release_local(profile_dir: Path, me: str, item: dict[str, Any]) -> None:
    per = (item.get("per_person") or {}).get(me) or {}
    reminders.clear_reminder(profile_dir, per.get("reminder"))
    if per.get("calendar_event_id"):
        _safe_mark(profile_dir, per["calendar_event_id"], cancel=True)


def _safe_mark(profile_dir: Path, event_id: str, *, cancel: bool) -> None:
    service = build_service(profile_dir, "personal")
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return
    try:
        if cancel:
            mark_cancelled(service, event_id)
        else:
            mark_done(service, event_id)
    except Exception:
        return


def _upsert_calendar_copy(
    profile_dir: Path,
    item: dict[str, Any],
    existing_id: str | None,
) -> str | None:
    service = build_service(profile_dir, "personal")
    if isinstance(service, dict) and service.get("error") == AUTH_NEEDED:
        return existing_id
    title = str(item.get("title") or "Shared")
    start = item.get("start") or item.get("at")
    end = item.get("end")
    date_s = item.get("date") or item.get("due")
    kwargs: dict[str, Any] = {"title": title, "description": item.get("body") or None}
    if start:
        try:
            # Already ISO
            parse_aware(str(start))
            kwargs["start"] = str(start)
            if end:
                kwargs["end"] = str(end)
        except ValueError:
            if date_s and ":" in str(start):
                kwargs["start"] = local_at(str(date_s), str(start)).isoformat(timespec="seconds")
                if end:
                    kwargs["end"] = local_at(str(date_s), str(end)).isoformat(timespec="seconds")
    elif date_s:
        kwargs["all_day"] = str(date_s)
    else:
        return existing_id
    if item.get("repeat") == "weekly":
        kwargs["rrule"] = "FREQ=WEEKLY"
    try:
        if existing_id:
            update_event(service, existing_id, **kwargs)
            return existing_id
        created = create_event(service, **{k: v for k, v in kwargs.items() if v is not None})
        return created.get("id")
    except Exception:
        return existing_id
