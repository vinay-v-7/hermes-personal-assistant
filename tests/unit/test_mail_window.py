from datetime import datetime, timezone

from lib.mail import in_window


def test_keeps_mail_inside_two_days(now):
    assert in_window("2026-10-30T12:00:00+00:00", now=now, days=2)
    assert in_window("2026-10-31T11:59:00+00:00", now=now, days=2)


def test_drops_mail_older_than_two_days(now):
    assert not in_window("2026-10-28T11:59:00+00:00", now=now, days=2)


def test_naive_dates_are_treated_as_utc(now):
    assert in_window(datetime(2026, 10, 30, 15, 0), now=now)


def test_narrower_window(now):
    assert not in_window("2026-10-29T11:00:00+00:00", now=now, days=1)
