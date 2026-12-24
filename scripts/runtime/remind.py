#!/usr/bin/env python3
"""Print due cron-outbox messages. Hermes --no-agent delivers stdout to Telegram."""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path

from lib.clock import add_elapsed, now_local, parse_aware
from lib.profile import resolve_profile_dir, workspace_dir
from lib.store import locked


def main() -> int:
    profile_dir = resolve_profile_dir(Path(__file__))
    box = workspace_dir(profile_dir) / "cron-outbox"
    if not box.is_dir():
        return 0
    now = now_local()
    lines: list[str] = []
    lock = box / "outbox.lock"
    with locked(lock):
        for path in sorted(box.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                when = parse_aware(str(data.get("at") or ""))
            except (ValueError, json.JSONDecodeError, OSError):
                continue
            if when > add_elapsed(now, timedelta(minutes=2)):
                continue
            text = str(data.get("text") or data.get("title") or "").strip()
            if text:
                lines.append(text)
            path.unlink(missing_ok=True)
    if lines:
        sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
