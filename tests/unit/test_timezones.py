"""Each person's own zone: clock gaps, repeated hours, real elapsed time, zone names."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from lib import clock, settings
from lib.clock import add_elapsed, elapsed, localize, local_at, now_local
from tests.unit.conftest import settings_text

ZONES = ["America/New_York", "Asia/Kolkata", "Europe/Berlin", "UTC"]


def use_zone(path, zone: str) -> None:
    """Both people in one zone. Clears the settings cache so the new file is read."""
    path.write_text(settings_text(zone, zone), encoding="utf-8")
    settings._cache = None


@pytest.fixture
def new_york(_assistant_settings):
    use_zone(_assistant_settings, "America/New_York")


def test_new_york_gap_moves_to_next_valid_minute(new_york):
    # 8 March 2026: clocks jump from 02:00 to 03:00 in New York, so 02:30 does not exist.
    dt, note = localize(datetime(2026, 3, 8, 2, 30))
    assert dt.strftime("%Y-%m-%d %H:%M") == "2026-03-08 03:00"
    assert dt.utcoffset() == timedelta(hours=-4)
    assert note is not None and "02:30" in note and "03:00" in note


def test_new_york_repeated_hour_uses_first_occurrence(new_york):
    # 1 November 2026: 01:30 happens twice. The first one is still on daylight time (UTC-4).
    dt, note = localize(datetime(2026, 11, 1, 1, 30))
    assert dt.strftime("%H:%M") == "01:30"
    assert dt.utcoffset() == timedelta(hours=-4)
    assert note is None


def test_gap_is_reported_with_the_clock_time_asked_for(new_york):
    value, note = clock.local_at_note("2026-03-08", "02:30")
    assert value.strftime("%H:%M") == "03:00"
    assert note


@pytest.mark.parametrize("zone", ZONES)
def test_daily_nine_am_stays_at_nine_across_changes(_assistant_settings, zone):
    """A daily 09:00 reminder keeps its wall-clock time on the days the clocks change."""
    use_zone(_assistant_settings, zone)
    days = ["2026-03-07", "2026-03-08", "2026-03-09", "2026-03-28", "2026-03-29", "2026-03-30",
            "2026-10-24", "2026-10-25", "2026-10-26", "2026-10-31", "2026-11-01", "2026-11-02"]
    for day in days:
        value, note = clock.local_at_note(day, "09:00")
        assert value.strftime("%H:%M") == "09:00", (zone, day)
        assert note is None, (zone, day)


def test_add_three_hours_across_spring_forward_is_real_time(new_york):
    start, _ = localize(datetime(2026, 3, 8, 1, 0))  # 01:00 EST
    later = add_elapsed(start, timedelta(hours=3))  # 06:00 UTC + 3h = 09:00 UTC = 05:00 EDT
    assert later.strftime("%H:%M") == "05:00"
    assert elapsed(later, start) == timedelta(hours=3)


def test_elapsed_across_fall_back_is_real_time(new_york):
    earlier, _ = localize(datetime(2026, 11, 1, 0, 30))  # 00:30 EDT = 04:30 UTC
    later, _ = localize(datetime(2026, 11, 1, 3, 0))  # 03:00 EST = 08:00 UTC
    assert elapsed(later, earlier) == timedelta(hours=3, minutes=30)


def test_in_three_hours_uses_real_time(new_york):
    now, _ = localize(datetime(2026, 3, 8, 1, 0))  # 01:00 EST, the morning the clocks go forward
    payload = clock.resolve("in 3 hours", now=now)
    assert payload["candidates"][0]["at"] == "2026-03-08T05:00:00-04:00"


@pytest.mark.parametrize("zone, expected", [
    ("America/New_York", ("EST", "EDT")),
    ("Asia/Kolkata", ("IST", "IST")),
    ("Europe/Berlin", ("CET", "CEST")),
    ("UTC", ("UTC", "UTC")),
])
def test_zone_names_come_from_the_zone(_assistant_settings, zone, expected):
    use_zone(_assistant_settings, zone)
    winter = local_at("2026-01-15", "12:00")
    summer = local_at("2026-07-15", "12:00")
    assert winter.tzname() == expected[0]
    assert summer.tzname() == expected[1]
    assert clock.describe(winter).endswith(expected[0])


def test_every_zone_loads(_assistant_settings):
    for zone in ZONES:
        use_zone(_assistant_settings, zone)
        assert now_local().tzinfo is not None
