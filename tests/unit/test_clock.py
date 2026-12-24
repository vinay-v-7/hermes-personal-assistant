"""Deterministic dates and weekdays. The model never counts days by hand."""

from datetime import date, datetime

import pytest

from lib.clock import (
    check_weekday,
    day_of,
    describe_day,
    describe_value,
    now_payload,
    parse_day,
    reject_past_day,
    resolve,
)
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")

# Tue 3 Nov 2026, 16:00 IST.
NOW = datetime(2026, 11, 3, 16, 0, tzinfo=IST)


def dates(text, now=NOW):
    return [c["date"] for c in resolve(text, now=now)["candidates"]]


def test_now_payload_has_weekday_table():
    payload = now_payload(NOW)
    assert payload["weekday"] == "Tuesday"
    assert payload["described"] == "Tue 3 Nov 2026, 16:00 IST"
    assert payload["this_week"] == "Mon 2 Nov 2026 to Sun 8 Nov 2026"
    assert payload["upcoming"][0] == "2026-11-03 Tuesday (today)"
    assert payload["upcoming"][1] == "2026-11-04 Wednesday (tomorrow)"
    assert payload["upcoming"][3] == "2026-11-06 Friday"
    assert len(payload["upcoming"]) == 14


@pytest.mark.parametrize(
    "text, expected",
    [
        ("today", ["2026-11-03"]),
        ("tomorrow", ["2026-11-04"]),
        ("tomorrow evening", ["2026-11-04"]),
        ("day after tomorrow", ["2026-11-05"]),
        ("friday", ["2026-11-06"]),
        ("this friday", ["2026-11-06"]),
        ("Fri", ["2026-11-06"]),
        ("friday evening", ["2026-11-06"]),
        ("monday", ["2026-11-09"]),
        ("in 3 days", ["2026-11-06"]),
        ("in 2 weeks", ["2026-11-17"]),
        ("6 nov", ["2026-11-06"]),
        ("6th November", ["2026-11-06"]),
        ("Nov 6", ["2026-11-06"]),
        ("november 6, 2027", ["2027-11-06"]),
        ("2026-12-25", ["2026-12-25"]),
        ("this weekend", ["2026-11-07"]),
        ("next week", ["2026-11-09"]),
        ("the 1st", ["2026-12-01"]),
    ],
)
def test_resolve_single_day(text, expected):
    result = resolve(text, now=NOW)
    assert dates(text) == expected
    assert result["ambiguous"] is False


def test_bare_weekday_said_on_that_weekday_is_ambiguous():
    result = resolve("tuesday", now=NOW)
    assert result["ambiguous"] is True
    assert dates("tuesday") == ["2026-11-03", "2026-11-10"]
    assert "Tue 3 Nov 2026 or Tue 10 Nov 2026?" == result["ask"]


def test_next_weekday_asks_when_two_readings_differ():
    # On a Tuesday, "next Friday" could be in 3 days or in 10.
    assert dates("next friday") == ["2026-11-06", "2026-11-13"]
    assert resolve("next friday", now=NOW)["ambiguous"] is True


def test_next_weekday_is_single_when_readings_agree():
    saturday = datetime(2026, 11, 7, 10, 0, tzinfo=IST)
    assert dates("next friday", now=saturday) == ["2026-11-13"]


def test_weekday_date_mismatch_is_flagged():
    result = resolve("Friday 7 Nov", now=NOW)
    assert result["ambiguous"] is True
    assert dates("Friday 7 Nov") == ["2026-11-06", "2026-11-07"]
    assert "Sat 7 Nov 2026 is a Saturday, not a Friday" in result["note"]


def test_weekday_date_match_is_single():
    assert dates("Friday 6 Nov") == ["2026-11-06"]
    assert resolve("Friday 6 Nov", now=NOW)["ambiguous"] is False


def test_month_day_without_year_rolls_forward_when_past():
    result = resolve("2 Jan", now=NOW)
    assert dates("2 Jan") == ["2027-01-02"]
    assert "2027" in result["note"]


def test_times():
    one = resolve("tomorrow 17:30", now=NOW)["candidates"]
    assert [c["at"] for c in one] == ["2026-11-04T17:30:00+05:30"]
    assert one[0]["at_described"] == "Wed 4 Nov 2026, 17:30 IST"
    pm = resolve("friday 5pm", now=NOW)["candidates"]
    assert [c["at"] for c in pm] == ["2026-11-06T17:00:00+05:30"]
    noon = resolve("friday at noon", now=NOW)["candidates"]
    assert [c["at"] for c in noon] == ["2026-11-06T12:00:00+05:30"]


def test_time_without_am_pm_is_ambiguous():
    result = resolve("friday at 5", now=NOW)
    assert result["ambiguous"] is True
    assert [c["at"] for c in result["candidates"]] == [
        "2026-11-06T05:00:00+05:30",
        "2026-11-06T17:00:00+05:30",
    ]


def test_past_candidate_warns():
    result = resolve("today at 9am", now=NOW)
    assert result["candidates"][0]["past"] is True
    assert "warning" in result


@pytest.mark.parametrize("text", ["blah", "31 feb", "the 32nd"])
def test_unreadable_raises(text):
    with pytest.raises(ValueError):
        resolve(text, now=NOW)


def test_ist_at_combines_day_and_time():
    from lib.clock import local_at

    dt = local_at("2026-12-16", "09:30")
    assert dt.year == 2026 and dt.month == 12 and dt.day == 16
    assert dt.hour == 9 and dt.minute == 30
    assert str(dt.tzinfo) == str(IST) or dt.utcoffset().total_seconds() == 5.5 * 3600
    with pytest.raises(ValueError):
        local_at("2026-12-16", "9am")


def test_parse_day_is_strict():
    assert parse_day("2026-11-06") == date(2026, 11, 6)
    for bad in ("Friday", "06-11-2026", "2026-11-6", "2026-02-30", ""):
        with pytest.raises(ValueError):
            parse_day(bad)


def test_reject_past_day():
    assert reject_past_day(date(2026, 11, 3), now=NOW) == date(2026, 11, 3)
    with pytest.raises(ValueError, match="past"):
        reject_past_day(date(2026, 11, 2), now=NOW)


def test_check_weekday():
    check_weekday(date(2026, 11, 6), "fri")
    check_weekday(date(2026, 11, 6), "Friday")
    check_weekday(date(2026, 11, 6), None)
    with pytest.raises(ValueError, match="is a Friday, not a Thursday"):
        check_weekday(date(2026, 11, 6), "thu")
    with pytest.raises(ValueError, match="unknown weekday"):
        check_weekday(date(2026, 11, 6), "someday")


def test_describe_helpers_convert_to_ist():
    assert describe_day(date(2026, 11, 6)) == "Fri 6 Nov 2026"
    # 20:00 UTC on the 5th is 01:30 IST on Friday the 6th.
    assert describe_value("2026-11-05T20:00:00+00:00") == "Fri 6 Nov, 01:30"
    assert describe_value("2026-11-06") == "Fri 6 Nov"
    assert describe_value("not a date") == "not a date"
    assert day_of("2026-11-05T20:00:00+00:00") == "2026-11-06"
    assert day_of("2026-11-06") == "2026-11-06"
    assert day_of(None) is None
