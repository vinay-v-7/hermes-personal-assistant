import json
from datetime import datetime

import pytest

from lib.clock import describe, iso_week_label, now_local, parse_aware, reject_past
from lib.lockfile import LockBusy
from lib.store import atomic_write_json, locked
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def test_atomic_write_json_replaces(tmp_path):
    path = tmp_path / "data.json"
    atomic_write_json(path, {"n": 1})
    atomic_write_json(path, {"n": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"n": 2}


def test_locked_retry_then_success(tmp_path):
    path = tmp_path / "x.lock"
    first = None
    with locked(path):
        with pytest.raises(LockBusy):
            with locked(path, retries=2, sleep_sec=0.01):
                pass
    with locked(path, retries=2, sleep_sec=0.01):
        first = True
    assert first is True


def test_iso_week_label_monday_start():
    sunday = datetime(2026, 11, 1, 12, 0, tzinfo=IST)
    monday = datetime(2026, 11, 2, 12, 0, tzinfo=IST)
    assert iso_week_label(sunday) == "2026-W44"
    assert iso_week_label(monday) == "2026-W45"


def test_describe_is_locale_safe():
    dt = datetime(2026, 11, 6, 17, 0, tzinfo=IST)
    assert describe(dt) == "Fri 6 Nov 2026, 17:00 IST"


def test_parse_aware_rejects_naive_and_past():
    with pytest.raises(ValueError, match="timezone"):
        parse_aware("2026-11-06T17:00:00")
    past = parse_aware("2020-01-01T00:00:00+05:30")
    with pytest.raises(ValueError, match="past"):
        reject_past(past, now=now_local())
