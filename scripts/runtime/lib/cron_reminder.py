"""One-shot Telegram reminders via cron-outbox + hermes cron create."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .profile import workspace_dir


class CronReminderError(ValueError):
    pass


def hermes_bin() -> str:
    explicit = os.environ.get("HERMES_BIN")
    if explicit:
        return explicit
    found = shutil.which("hermes")
    local = os.environ.get("LOCALAPPDATA", "")
    if not found and os.name == "nt" and local:
        candidate = Path(local) / "hermes" / "bin" / "hermes.exe"
        if candidate.is_file():
            return str(candidate)
    if not found:
        raise CronReminderError("hermes is not installed")
    return found


def queue_reminder(
    profile_dir: Path,
    title: str,
    at: str,
    text: str,
    key: str | None = None,
) -> Path:
    folder = workspace_dir(profile_dir) / "cron-outbox"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{key}.json" if key else f"{uuid.uuid4().hex[:10]}.json"
    path = folder / name
    path.write_text(
        json.dumps({"at": at, "title": title, "text": text}, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def schedule_reminder_cron(profile: str, at: datetime, name: str) -> dict[str, Any]:
    schedule = f"{at.minute} {at.hour} {at.day} {at.month} *"
    cmd = [
        hermes_bin(),
        "-p",
        profile,
        "cron",
        "create",
        schedule,
        "--name",
        name,
        "--no-agent",
        "--script",
        "remind.py",
        "--deliver",
        "telegram",
        "--repeat",
        "1",
        "--interpreter",
        sys.executable,  # the venv Python that runs this code; cron's own Python lacks our packages
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return {
        "ok": result.returncode == 0,
        "schedule": schedule,
        "name": name,
        "stderr": (result.stderr or "").strip(),
        "stdout": (result.stdout or "").strip(),
    }
