"""Demo board: fictional people and data in a temporary Hermes home, deleted on exit.

Only 127.0.0.1 is served, and only for requests whose Host header is 127.0.0.1 or localhost.
No Hermes, Telegram, calendar or key is used. The clock is fixed so screenshots repeat.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from . import lists_store, notes_store, shared_store
from .board_server import BoardHandler
from .clock import set_fixed_now
from .mail import TaskStore
from .profile import workspace_dir

DEMO_HOST = "127.0.0.1"
DEMO_PORT = 8790
ALLOWED_HOSTS = ("127.0.0.1", "localhost")
FIXED_NOW = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)  # 09:00 in New York

_DEMO_ENV = ("HERMES_HOME", "ASSISTANT_SETTINGS", "ASSISTANT_PERSON", "ASSISTANT_DEMO")


def settings_text(people: int) -> str:
    lines = [
        "[general]",
        'language = "en"',
        'country = "US"',
        'city = "Demo City"',
        'currency = "USD"',
        "",
        "[[people]]",
        'slug = "person1"',
        'name = "Alex"',
        'address = "Alex"',
        'bot_name = "Echo"',
        'timezone = "America/New_York"',
        'digest_sections = ["articles", "news", "videos"]',
        'writing = ["linkedin_post"]',
    ]
    if people == 2:
        lines += [
            "",
            "[[people]]",
            'slug = "person2"',
            'name = "Sam"',
            'address = "Sam"',
            'bot_name = "Nova"',
            'timezone = "Europe/Berlin"',
            'digest_sections = ["articles", "news", "videos"]',
            'writing = ["linkedin_post", "medium"]',
        ]
    return "\n".join(lines) + "\n"


def seed(profile_dir: Path, people: int) -> None:
    """Write fictional rows through the same stores the real board uses."""
    store = TaskStore(workspace_dir(profile_dir) / "tasks.json")
    store.add_manual(title="Call the dentist", scope="personal", due="2026-12-17")
    store.add_manual(title="Renew passport photos", scope="professional", due="2026-12-18", priority="high")
    store.add_manual(title="Plan the weekend trip", scope="personal")
    assignee = "both" if people == 2 else "person1"
    shared_store.add_item("task", {"title": "Buy milk", "assignee": assignee}, by="person1")
    shared_store.add_item("list", {"title": "Party supplies", "assignee": assignee}, by="person1")
    groceries = lists_store.add_list(profile_dir, "Groceries")
    for text in ("Oat milk", "Lemons", "Coffee beans"):
        lists_store.add_item(profile_dir, groceries["id"], text)
    notes_store.add_note(profile_dir, "Reading list", "Three books for January. Start with the short one.")


def prepare(root: Path, people: int) -> Path:
    """Build the demo home under root and point this process at it. Returns the profile folder."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "assistant.toml").write_text(settings_text(people), encoding="utf-8")
    profile_dir = root / "hermes" / "profiles" / "person1"
    (profile_dir / "workspace").mkdir(parents=True)
    os.environ["HERMES_HOME"] = str(root / "hermes")
    os.environ["ASSISTANT_SETTINGS"] = str(root / "assistant.toml")
    os.environ["ASSISTANT_PERSON"] = "person1"
    os.environ["ASSISTANT_DEMO"] = "1"
    set_fixed_now(FIXED_NOW)
    seed(profile_dir, people)
    return profile_dir


class DemoHandler(BoardHandler):
    """Same routes as serve. Sign-in is replaced by the demo user, and only local Host names are answered."""

    def parse_request(self) -> bool:
        ok = super().parse_request()
        if ok:
            host = (self.headers.get("Host") or "").split(":", 1)[0].strip().lower()
            if host not in ALLOWED_HOSTS:
                self._error(403, "The demo answers only on this computer.")
                return False
        return ok

    def _auth(self) -> dict[str, Any]:
        return {"demo": True}


def create_demo_server(profile_dir: Path, port: int) -> ThreadingHTTPServer:
    """Always binds 127.0.0.1. There is no host argument, so the demo cannot listen elsewhere."""
    handler = type("DemoBound", (DemoHandler,), {"profile_dir": profile_dir})
    return ThreadingHTTPServer((DEMO_HOST, port), handler)


def run_demo(people: int = 2, port: int = DEMO_PORT) -> int:
    saved = {key: os.environ.get(key) for key in _DEMO_ENV}
    with tempfile.TemporaryDirectory(prefix="board-demo-") as tmp:
        try:
            profile_dir = prepare(Path(tmp), people)
            # Reminders would start Hermes. Block that for the demo's lifetime.
            with mock.patch("lib.cron_reminder.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")):
                server = create_demo_server(profile_dir, port)
                print(f"Demo board: http://{DEMO_HOST}:{port}/  (fictional data, Ctrl+C to stop)")
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    server.server_close()
        finally:
            set_fixed_now(None)
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    return 0
