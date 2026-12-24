from datetime import datetime

from lib.profile import display_name
from brief import evening_buckets, format_task, render_brief, render_evening, task_buckets
import pytest
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def test_display_name_maps_folder_slugs():
    assert display_name("person1") == "Alex"
    assert display_name("person2") == "Sam"
    assert display_name("unknown") == "unknown"


def test_task_buckets_priority_and_overdue():
    start = datetime(2026, 11, 2, 0, 0, tzinfo=IST)
    end = datetime(2026, 11, 3, 0, 0, tzinfo=IST)
    rows = [
        {"id": "1", "title": "late", "due": "2026-11-01", "done": False, "priority": "normal"},
        {"id": "2", "title": "today high", "due": "2026-11-02", "done": False, "priority": "high"},
        {"id": "3", "title": "today normal", "due": "2026-11-02", "done": False, "priority": "normal"},
        {"id": "4", "title": "later", "due": "2026-11-10", "done": False, "priority": "normal"},
        {"id": "5", "title": "done", "due": "2026-11-02", "done": True, "priority": "high"},
    ]
    buckets = task_buckets(rows, start, end)
    assert [row["title"] for row in buckets["overdue"]] == ["late"]
    assert [row["title"] for row in buckets["today"]] == ["today high", "today normal"]
    assert [row["title"] for row in buckets["open"]] == ["later"]


def test_render_brief_sections():
    text = render_brief(
        profile="Sam",
        kind="full",
        calendar=["(personal) Standup 10:00"],
        reminders=["Ping design"],
        buckets={
            "overdue": [{"title": "late", "due": "2026-10-01", "priority": "high"}],
            "today": [{"title": "today", "due": "2026-11-02", "priority": "normal"}],
            "open": [],
        },
        needs_reply=["(professional) Permit"],
        notes=["2026-11-02-site.md: Site"],
        plain=True,
    )
    assert text.startswith("Today · Sam")
    assert "Calendar" in text
    assert "Needs reply" in text
    assert "HIGH late" in format_task(
        {"title": "late", "due": "2026-10-01", "priority": "high"}, plain=True
    )
    assert "(professional) Permit" in text


def test_evening_buckets_and_all_clear():
    now = datetime(2026, 11, 3, 19, 0, tzinfo=IST)
    day = "2026-11-03"
    rows = [
        {"id": "1", "title": "late", "due": "2026-11-01", "done": False, "priority": "normal"},
        {"id": "2", "title": "due today", "due": day, "done": False, "priority": "high"},
        {
            "id": "3",
            "title": "ping",
            "due": None,
            "at": "2026-11-03T09:00:00+05:30",
            "done": False,
            "priority": "normal",
        },
        {"id": "4", "title": "with at", "due": day, "at": "2026-11-03T20:00:00+05:30", "done": False},
    ]
    buckets = evening_buckets(rows, day, now)
    assert [r["title"] for r in buckets["overdue"]] == ["late"]
    assert [r["title"] for r in buckets["today"]] == ["due today"]
    assert [r["title"] for r in buckets["reminders"]] == ["ping", "with at"]
    clear = render_evening(profile="Sam", buckets={"overdue": [], "today": [], "reminders": []}, day=day)
    assert clear.startswith("Sam ·")
    assert "All clear for today." in clear
