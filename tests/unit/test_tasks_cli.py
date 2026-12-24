import json
import subprocess
import sys
from argparse import Namespace
from datetime import datetime
from pathlib import Path

import pytest

from lib.mail import TaskStore
from tasks import cmd_add, cmd_done, cmd_find, cmd_now, parse_at_arg
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def test_now_shape():
    payload = cmd_now()
    assert payload["tz"] == "IST"
    assert payload["date"].count("-") == 2
    assert "iso" in payload
    assert payload["weekday"] in {
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    }


def test_past_time_rejected():
    with pytest.raises(ValueError, match="past"):
        parse_at_arg(
            "2020-01-01T09:00:00+05:30",
            now=datetime(2026, 11, 2, 12, 0, tzinfo=IST),
        )
    with pytest.raises(ValueError, match="timezone"):
        parse_at_arg("2026-12-01T09:00:00")


def test_find_and_done(tmp_path):
    profile = tmp_path / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    store = TaskStore(profile / "workspace" / "tasks.json")
    store.add_manual(title="Call the bank", scope="personal")
    store.add_manual(title="Site visit", scope="professional")
    found = cmd_find(profile, Namespace(text="bank"))
    assert len(found["tasks"]) == 1
    assert found["tasks"][0]["title"] == "Call the bank"
    done = cmd_done(profile, Namespace(id=found["tasks"][0]["id"]))
    assert done["done"] is True
    assert store.list()[0]["done"] is True


def test_add_returns_described_time(tmp_path):
    from datetime import timedelta

    from lib.clock import describe, now_local

    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    when = (now_local() + timedelta(days=14)).replace(hour=17, minute=0, second=0, microsecond=0)
    args = Namespace(
        title="Call the bank",
        scope="personal",
        due=when.strftime("%Y-%m-%d"),
        at=when.isoformat(timespec="seconds"),
        priority="high",
        remind=False,
    )
    payload = cmd_add(profile, args)
    assert payload["at_described"] == describe(when)
    assert payload["task"]["priority"] == "high"


def test_add_remind_and_done_clears_outbox(tmp_path, monkeypatch):
    from datetime import timedelta

    from lib.clock import now_local
    from lib import reminders

    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    monkeypatch.setattr(
        reminders,
        "schedule_reminder_cron",
        lambda *a, **k: {"ok": True},
    )
    when = (now_local() + timedelta(days=3)).replace(hour=9, minute=30, second=0, microsecond=0)
    args = Namespace(
        title="Remind me",
        scope="personal",
        due=when.strftime("%Y-%m-%d"),
        at=when.isoformat(timespec="seconds"),
        priority="normal",
        remind=True,
        weekday=None,
    )
    payload = cmd_add(profile, args)
    ref = payload["task"]["reminder"]
    assert reminders.is_outbox(ref)
    key = reminders.outbox_key(ref)
    outbox = profile / "workspace" / "cron-outbox" / f"{key}.json"
    assert outbox.is_file()
    cmd_done(profile, Namespace(id=payload["task"]["id"]))
    assert not outbox.is_file()


CONCURRENT = r"""
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from lib.mail import TaskStore

store = TaskStore(Path(sys.argv[2]))
kind = sys.argv[3]
token = sys.argv[4]
if kind == "manual":
    store.add_manual(title="manual-" + token, scope="personal")
else:
    store.upsert_email(
        message_id="<" + token + "@mail.example.com>",
        subject="mail " + token,
        counterpart="a@b.c",
        mailbox="personal",
    )
print("ok", flush=True)
"""


def test_atomic_save_under_concurrent_mail_upsert(tmp_path):
    runtime = Path(__file__).resolve().parents[2] / "scripts" / "runtime"
    path = tmp_path / "tasks.json"
    procs = []
    for i in range(4):
        procs.append(
            subprocess.Popen(
                [sys.executable, "-c", CONCURRENT, str(runtime), str(path), "manual", str(i)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
        procs.append(
            subprocess.Popen(
                [sys.executable, "-c", CONCURRENT, str(runtime), str(path), "email", str(i)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
    for proc in procs:
        stdout, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, stderr
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["tasks"] if isinstance(data, dict) else data
    assert len(rows) == 8
