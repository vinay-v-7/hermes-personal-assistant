from datetime import date, timedelta
from pathlib import Path

import pytest

from lib.clock import now_local, week_bounds
from lib import timetable_store


def _future_day(offset: int = 1) -> date:
    return now_local().date() + timedelta(days=offset)


def test_add_move_delete(tmp_path):
    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    day = _future_day(2)
    block = timetable_store.add_block(
        profile,
        date_s=day.isoformat(),
        start="09:00",
        end="11:00",
        title="Deep work",
        notes="Library",
    )
    assert block["id"].startswith("b-")
    md = list((profile / "workspace" / "timetables").glob("*.md"))
    assert md and "Deep work" in md[0].read_text(encoding="utf-8")
    moved = timetable_store.update_block(profile, block["id"], start="10:00", end="12:00")
    assert moved["start"] == "10:00"
    removed = timetable_store.delete_block(profile, block["id"])
    assert removed["id"] == block["id"]
    assert timetable_store.get_block(profile, block["id"]) is None


def test_weekly_repeat_expands(tmp_path):
    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    day = _future_day(1)
    timetable_store.add_block(
        profile,
        date_s=day.isoformat(),
        start="09:00",
        end="10:00",
        title="Standup",
        repeat="weekly",
    )
    end = day + timedelta(days=21)
    rows = timetable_store.blocks_in_range(profile, day, end)
    assert len(rows) >= 3
    assert all(r["title"] == "Standup" for r in rows)


def test_render_md_skill_format():
    doc = {
        "kind": "weekly",
        "week_start": "2026-12-14",
        "blocks": [
            {
                "id": "b-1",
                "date": "2026-12-16",
                "start": "09:00",
                "end": "11:00",
                "title": "Deep work",
                "notes": "Library",
            }
        ],
    }
    text = timetable_store.render_md(doc)
    assert "| Day | Start | End | Block | Notes |" in text
    assert "Deep work" in text
    assert "09:00" in text


def test_import_md_reports_9am(tmp_path):
    path = tmp_path / "2026-12-14-weekly.md"
    path.write_text(
        """# Week of 2026-12-14

| Day | Start | End | Block | Notes |
|-----|-------|-----|-------|-------|
| Wed | 09:00 | 11:00 | Deep work | Library |
| Thu | 9am | 10:00 | Bad | x |
""",
        encoding="utf-8",
    )
    doc, unparsed = timetable_store.import_md(path)
    assert len(doc["blocks"]) == 1
    assert any("9am" in row for row in unparsed)
