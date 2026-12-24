"""Keyed cron-outbox reminders. Moving reuses the same key."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .clock import parse_aware, to_local
from .cron_reminder import queue_reminder, schedule_reminder_cron
from .profile import resolve_profile_name, workspace_dir

OUTBOX_PREFIX = "outbox:"


def is_outbox(ref: str | None) -> bool:
    return bool(ref) and str(ref).startswith(OUTBOX_PREFIX)


def outbox_key(ref: str) -> str:
    return str(ref)[len(OUTBOX_PREFIX) :]


def set_reminder(
    profile_dir: Path,
    profile: str | None,
    key: str,
    title: str,
    at_iso: str,
    text: str,
) -> str:
    """Write/overwrite cron-outbox/<key>.json and schedule a one-shot cron."""
    profile = profile or resolve_profile_name(profile_dir)
    at_dt = to_local(parse_aware(at_iso))
    queue_reminder(profile_dir, title=title, at=at_iso, text=text, key=key)
    name = f"{key}-{at_dt.strftime('%H%M')}"
    schedule_reminder_cron(profile, at_dt, name=name)
    return f"{OUTBOX_PREFIX}{key}"


def clear_reminder(profile_dir: Path, ref: str | None) -> bool:
    if not is_outbox(ref):
        return False
    path = workspace_dir(profile_dir) / "cron-outbox" / f"{outbox_key(str(ref))}.json"
    if path.is_file():
        path.unlink()
        return True
    return False
