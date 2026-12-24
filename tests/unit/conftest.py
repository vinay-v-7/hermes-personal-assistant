from __future__ import annotations

import os
import socket
import subprocess
import types
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest


def settings_text(zone_one: str = "America/New_York", zone_two: str = "Europe/Berlin") -> str:
    """Two made-up people, each in their own time zone. Never a real name, address or city."""
    return f"""
[general]
language = "en"
country = "US"
city = "Riverton"
currency = "USD"

[[people]]
slug = "person1"
name = "Alex"
address = "Alex"
bot_name = "Echo"
timezone = "{zone_one}"
writing = ["linkedin_post", "linkedin_article"]
digest_sections = ["articles", "news", "videos", "jobs", "fellowships"]

[[people]]
slug = "person2"
name = "Sam"
address = "Sam"
bot_name = "Nova"
timezone = "{zone_two}"
writing = ["linkedin_post", "medium"]
digest_sections = ["articles", "news", "videos", "instagram", "events"]

[people.events]
audience = "software engineers"
max_price = 500
"""


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 10, 31, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _assistant_settings(tmp_path, monkeypatch):
    """Every test gets its own settings file, outside the repo and outside the Hermes home."""
    from lib import settings

    path = tmp_path / "assistant-settings" / "assistant.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(settings_text(), encoding="utf-8")
    monkeypatch.setenv("ASSISTANT_SETTINGS", str(path))
    monkeypatch.setenv("ASSISTANT_PERSON", "person1")
    monkeypatch.setattr(settings, "_cache", None)
    return path


@pytest.fixture
def kolkata(_assistant_settings):
    """Both people in Asia/Kolkata. Used by tests whose expected text says +05:30 or IST."""
    from lib import settings

    _assistant_settings.write_text(settings_text("Asia/Kolkata", "Asia/Kolkata"), encoding="utf-8")
    settings._cache = None
    return ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def _no_hermes(monkeypatch):
    """Never start the real hermes program from a test. Reports success."""
    from lib import cron_reminder

    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    # Replace only the name cron_reminder sees. Patching subprocess.run itself would fake it for every test.
    monkeypatch.setattr(cron_reminder, "subprocess", types.SimpleNamespace(run=fake_run))
    return calls


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """With ASSISTANT_NO_NETWORK=1, any connection to a non-local address fails."""
    if os.environ.get("ASSISTANT_NO_NETWORK") != "1":
        return
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else ""
        if host not in ("127.0.0.1", "localhost", "::1", ""):
            raise OSError("network is blocked in tests")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
