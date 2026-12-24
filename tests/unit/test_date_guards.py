"""Scripts refuse wrong or mismatched dates, and every surface prints a weekday next to a date."""

from argparse import Namespace
from datetime import date, datetime, timedelta

import pytest

from brief import evening_buckets, format_task, render_brief, render_evening, task_buckets
from calendartool import check_event_weekday
from lib.clock import describe_day, now_local
from lib.gcal import describe_event, event_body, flag_conflicts
from lib.mail import TaskStore
from tasks import cmd_add, cmd_list, cmd_update
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def profile_dir(tmp_path):
    profile = tmp_path / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    return profile


def future(days=10, hour=17):
    return (now_local() + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def add_args(**kw):
    base = dict(title="Call the bank", scope="personal", due=None, at=None, priority="normal", weekday=None)
    base.update(kw)
    return Namespace(**base)


# --- tasks.py -------------------------------------------------------------


def test_add_rejects_non_iso_due(tmp_path):
    with pytest.raises(SystemExit):
        cmd_add(profile_dir(tmp_path), add_args(due="Friday"))


def test_add_rejects_past_due(tmp_path):
    yesterday = (now_local() - timedelta(days=1)).strftime("%Y-%m-%d")
    with pytest.raises(SystemExit):
        cmd_add(profile_dir(tmp_path), add_args(due=yesterday))


def test_add_rejects_due_and_at_on_different_days(tmp_path, capsys):
    when = future()
    other_day = (when + timedelta(days=1)).strftime("%Y-%m-%d")
    with pytest.raises(SystemExit):
        cmd_add(profile_dir(tmp_path), add_args(due=other_day, at=when.isoformat()))
    assert "different days" in capsys.readouterr().err


def test_add_rejects_wrong_weekday(tmp_path, capsys):
    when = future()
    wrong = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[(when.weekday() + 1) % 7]
    with pytest.raises(SystemExit):
        cmd_add(profile_dir(tmp_path), add_args(at=when.isoformat(), weekday=wrong))
    assert "not a" in capsys.readouterr().err


def test_add_accepts_right_weekday_and_describes_due(tmp_path):
    when = future()
    right = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[when.weekday()]
    payload = cmd_add(
        profile_dir(tmp_path),
        add_args(due=when.strftime("%Y-%m-%d"), at=when.isoformat(), weekday=right),
    )
    assert payload["due_described"] == describe_day(when)
    assert payload["at_described"].startswith(describe_day(when))


def test_update_at_moves_due_to_same_day(tmp_path):
    profile = profile_dir(tmp_path)
    first = future(days=5)
    payload = cmd_add(profile, add_args(due=first.strftime("%Y-%m-%d"), at=first.isoformat()))
    moved = future(days=8)
    out = cmd_update(
        profile,
        Namespace(
            id=payload["task"]["id"],
            due=None,
            at=moved.isoformat(),
            weekday=None,
            title=None,
            reminder=None,
            calendar_event_id=None,
        ),
    )
    assert out["task"]["due"] == moved.strftime("%Y-%m-%d")
    assert out["due_described"] == describe_day(moved)


def test_list_by_date_uses_ist_day_and_describes(tmp_path):
    profile = profile_dir(tmp_path)
    store = TaskStore(profile / "workspace" / "tasks.json")
    # 20:00 UTC on 5 Nov is 01:30 IST on 6 Nov.
    store.add_manual(title="late night", scope="personal", at="2026-11-05T20:00:00+00:00")
    rows = cmd_list(profile, Namespace(open=True, date="2026-11-06"))["tasks"]
    assert [r["title"] for r in rows] == ["late night"]
    assert rows[0]["at_described"] == "Fri 6 Nov 2026, 01:30 IST"
    with pytest.raises(SystemExit):
        cmd_list(profile, Namespace(open=True, date="Friday"))


# --- calendar -------------------------------------------------------------


def test_all_day_must_be_iso():
    assert event_body(title="Site visit", all_day="2026-11-07")["end"] == {"date": "2026-11-08"}
    with pytest.raises(ValueError):
        event_body(title="Site visit", all_day="7 Nov")


def test_calendar_weekday_guard():
    ok = Namespace(weekday="fri", start="2026-11-06T17:00:00+05:30", all_day=None)
    check_event_weekday(ok)
    bad = Namespace(weekday="thu", start="2026-11-06T17:00:00+05:30", all_day=None)
    with pytest.raises(ValueError, match="is a Friday, not a Thursday"):
        check_event_weekday(bad)
    all_day = Namespace(weekday="sat", start=None, all_day="2026-11-07")
    check_event_weekday(all_day)


def test_listed_events_carry_ist_when():
    events = [
        {"summary": "Standup", "start": {"dateTime": "2026-11-05T20:00:00Z"}, "end": {"dateTime": "2026-11-05T20:30:00Z"}},
        {"summary": "Holiday", "start": {"date": "2026-11-07"}, "end": {"date": "2026-11-08"}},
    ]
    flagged = flag_conflicts(events)
    assert flagged[0]["when"] == "Fri 6 Nov 2026, 01:30 IST"
    assert flagged[1]["when"] == "Sat 7 Nov 2026 (all day)"
    assert describe_event({}) == ""


# --- briefs ---------------------------------------------------------------


def test_week_brief_overdue_is_relative_to_today_not_monday():
    # Wednesday 4 Nov. A task due Monday 2 Nov is overdue even though it is in this week.
    today = datetime(2026, 11, 4, 0, 0, tzinfo=IST)
    rows = [
        {"id": "1", "title": "monday task", "due": "2026-11-02", "done": False},
        {"id": "2", "title": "friday task", "due": "2026-11-06", "done": False},
    ]
    buckets = task_buckets(rows, today, today + timedelta(days=1))
    assert [r["title"] for r in buckets["overdue"]] == ["monday task"]


def test_reminder_from_a_past_day_is_overdue():
    today = datetime(2026, 11, 4, 0, 0, tzinfo=IST)
    rows = [{"id": "1", "title": "old ping", "at": "2026-11-02T09:00:00+05:30", "done": False}]
    assert [r["title"] for r in task_buckets(rows, today, today)["overdue"]] == ["old ping"]
    now = datetime(2026, 11, 4, 19, 0, tzinfo=IST)
    assert [r["title"] for r in evening_buckets(rows, "2026-11-04", now)["overdue"]] == ["old ping"]


def test_brief_lines_show_weekdays():
    row = {"title": "Call", "at": "2026-11-06T17:00:00+05:30", "priority": "high"}
    assert format_task(row, plain=True) == "HIGH Call (Fri 6 Nov, 17:00)"
    due_only = {"title": "Pay rent", "due": "2026-11-06"}
    assert format_task(due_only, plain=True) == "Pay rent (Fri 6 Nov)"


def test_brief_headings_carry_the_date():
    empty = {"overdue": [], "today": [], "open": []}
    text = render_brief(
        profile="Sam", kind="full", calendar=[], reminders=[], buckets=empty,
        needs_reply=[], notes=[], plain=True, dates="Tue 3 Nov 2026",
    )
    assert text.startswith("Today · Sam · Tue 3 Nov 2026")
    evening = render_evening(profile="Sam", buckets={"overdue": [], "today": [], "reminders": []}, day="2026-11-03")
    assert "Tue 3 Nov 2026" in evening
    assert evening.startswith("Sam ·")


# --- handoff --------------------------------------------------------------


@pytest.mark.parametrize(
    "due, at, weekday",
    [
        ("Friday", None, None),
        ("2020-01-01", None, None),
        (None, "2020-01-01T09:00:00+05:30", None),
        ("2026-11-06", None, "thu"),
    ],
)
def test_handoff_send_rejects_bad_dates_before_anything_crosses(monkeypatch, due, at, weekday):
    import handoff

    monkeypatch.setattr(handoff, "now_local", lambda: datetime(2026, 11, 3, 16, 0, tzinfo=IST))
    sent = []
    monkeypatch.setattr(handoff, "append_record", lambda *a, **k: sent.append(a))
    args = Namespace(
        to="person1", kind="task", mode="assigned", title="Book tickets",
        due=due, at=at, weekday=weekday, scope="personal",
    )
    with pytest.raises(SystemExit):
        handoff.cmd_send("person2", args)
    assert sent == []
