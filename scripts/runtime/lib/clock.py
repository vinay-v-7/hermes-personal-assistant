"""Clock helpers in each person's own time zone. Shared so free models are not the source of 'today'.

Free models are poor at calendar arithmetic. They guess the weekday of a date, or the
date of "next Friday", and get it wrong. Everything here is deterministic so the
skills can hand the model a ready answer instead of asking it to count.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator

from . import settings
from .profile import ProfileError, resolve_profile_name

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEKDAYS_FULL = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
MONTHS_FULL = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)

UPCOMING_DAYS = 14


_person: ContextVar[str | None] = ContextVar("person", default=None)
_fixed_now: datetime | None = None  # set by demo mode only


@contextmanager
def use_person(slug: str) -> Iterator[None]:
    token = _person.set(slug)
    try:
        yield
    finally:
        _person.reset(token)


def active_slug() -> str:
    """Who is running: explicit, then this script's own folder, then tests and demo."""
    if _person.get():
        return _person.get()  # type: ignore[return-value]
    try:
        return resolve_profile_name()
    except ProfileError:
        slug = os.environ.get("ASSISTANT_PERSON")
        if slug:
            return slug
        raise


def local_tz():
    return settings.timezone_for(active_slug())


def set_fixed_now(value: datetime | None) -> None:
    global _fixed_now
    _fixed_now = value


def now_local() -> datetime:
    return (_fixed_now or datetime.now(timezone.utc)).astimezone(local_tz())


def to_local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=local_tz()) if dt.tzinfo is None else dt.astimezone(local_tz())


def add_elapsed(dt: datetime, delta: timedelta) -> datetime:
    """Add real hours or minutes. Adding to a zone-aware clock time would count wall-clock hours."""
    return (dt.astimezone(timezone.utc) + delta).astimezone(dt.tzinfo)


def elapsed(later: datetime, earlier: datetime) -> timedelta:
    """Real time between two datetimes. Same-zone subtraction ignores DST changes."""
    return later.astimezone(timezone.utc) - earlier.astimezone(timezone.utc)


def localize(naive: datetime) -> tuple[datetime, str | None]:
    """Clock time to real time. A skipped time moves to the next valid minute, with a note."""
    tz, wanted = local_tz(), naive
    for _ in range(24 * 60):
        dt = naive.replace(tzinfo=tz, fold=0)
        if dt.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) == naive:
            note = None if naive == wanted else (
                f"{wanted:%H:%M} does not exist that day because the clocks change, so {naive:%H:%M} is used")
            return dt, note
        naive += timedelta(minutes=1)
    raise ValueError("no valid local time that day")


def iso_week_label(dt: datetime | None = None) -> str:
    """ISO week label such as 2026-W45 (Monday start)."""
    dt = to_local(dt or now_local())
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def parse_aware(value: str) -> datetime:
    """Parse ISO-8601. Reject missing timezone."""
    text = (value or "").strip().replace("Z", "+00:00")
    if not text:
        raise ValueError("time is missing")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("time must be ISO-8601") from exc
    if dt.tzinfo is None:
        raise ValueError("time must include a timezone")
    return dt.astimezone(local_tz())


def parse_day(value: str) -> date:
    """Strict YYYY-MM-DD. Anything else ("Friday", "06-11-2026") is rejected."""
    text = (value or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError(f"date must be YYYY-MM-DD, got {value!r}")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"not a real calendar date: {value!r}") from exc


def local_at_note(day: str, hhmm: str) -> tuple[datetime, str | None]:
    """Combine a YYYY-MM-DD day with HH:MM into a real local datetime, plus a note if the clock skipped it."""
    d = parse_day(day)
    text = (hhmm or "").strip()
    if not re.fullmatch(r"\d{1,2}:\d{2}", text):
        raise ValueError(f"time must be HH:MM, got {hhmm!r}")
    hour_s, minute_s = text.split(":")
    hour, minute = int(hour_s), int(minute_s)
    if hour > 23 or minute > 59:
        raise ValueError(f"not a valid time: {hhmm!r}")
    return localize(datetime(d.year, d.month, d.day, hour, minute))


def local_at(day: str, hhmm: str) -> datetime:
    return local_at_note(day, hhmm)[0]


def day_of(value: Any) -> str | None:
    """Local calendar day (YYYY-MM-DD) of a stored `at` or `due` value, or None."""
    text = str(value or "").strip()
    if not text:
        return None
    if "T" in text:
        try:
            return parse_aware(text).strftime("%Y-%m-%d")
        except ValueError:
            return text[:10]
    return text[:10]


def reject_past(dt: datetime, *, now: datetime | None = None) -> datetime:
    now = now or now_local()
    if elapsed(dt, now) < timedelta(0):
        raise ValueError("time is in the past")
    return dt


def reject_past_day(day: date, *, now: datetime | None = None) -> date:
    today = to_local(now or now_local()).date()
    if day < today:
        raise ValueError(f"date is in the past ({describe_day(day)}; today is {describe_day(today)})")
    return day


def weekday_index(name: str) -> int:
    """'fri', 'Friday', 'FRI.' -> 4. Raises on anything else."""
    key = (name or "").strip().lower().rstrip(".")
    for index, full in enumerate(WEEKDAYS_FULL):
        if key and (full.lower() == key or full.lower().startswith(key) and len(key) >= 3):
            return index
    raise ValueError(f"unknown weekday {name!r}")


def check_weekday(day: date, expected: str | None) -> None:
    """Raise when the weekday the model believes in does not match the real date."""
    if not expected:
        return
    want = weekday_index(expected)
    if day.weekday() != want:
        raise ValueError(
            f"{day.isoformat()} is a {WEEKDAYS_FULL[day.weekday()]}, not a {WEEKDAYS_FULL[want]}. "
            "Run when.py resolve and use its date."
        )


def describe_day(day: date | datetime) -> str:
    """Fri 6 Nov 2026. Locale-independent."""
    if isinstance(day, datetime):
        day = to_local(day).date()
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]} {day.year}"


def describe(dt: datetime) -> str:
    """Fri 6 Nov 2026, 17:00 with the zone name. Locale-independent."""
    dt = to_local(dt)
    return f"{describe_day(dt)}, {dt.strftime('%H:%M')} {dt.tzname()}"


def describe_short(dt: datetime) -> str:
    """Fri 6 Nov, 17:00. For brief lines where the year is obvious."""
    dt = to_local(dt)
    return f"{WEEKDAYS[dt.weekday()]} {dt.day} {MONTHS[dt.month - 1]}, {dt.strftime('%H:%M')}"


def describe_value(value: Any, *, short: bool = True) -> str:
    """Human form of a stored `at` (ISO datetime) or `due` (YYYY-MM-DD). Falls back to the raw text."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        if "T" in text:
            dt = parse_aware(text)
            return describe_short(dt) if short else describe(dt)
        day = parse_day(text)
    except ValueError:
        return text
    label = describe_day(day)
    return label.rsplit(" ", 1)[0] if short else label


def week_bounds(day: date) -> tuple[date, date]:
    """Monday and Sunday of the ISO week that holds `day`."""
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def day_row(day: date, today: date) -> str:
    offset = (day - today).days
    tag = {0: " (today)", 1: " (tomorrow)", -1: " (yesterday)"}.get(offset, "")
    return f"{day.isoformat()} {WEEKDAYS_FULL[day.weekday()]}{tag}"


def now_payload(now: datetime | None = None) -> dict[str, Any]:
    """What `now` prints: the clock plus a lookup table so nothing is counted by hand."""
    n = to_local(now or now_local())
    today = n.date()
    monday, sunday = week_bounds(today)
    return {
        "iso": n.isoformat(timespec="seconds"),
        "weekday": WEEKDAYS_FULL[n.weekday()],
        "date": n.strftime("%Y-%m-%d"),
        "time": n.strftime("%H:%M"),
        "tz": n.tzname(),
        "zone": local_tz().key,
        "described": describe(n),
        "this_week": f"{describe_day(monday)} to {describe_day(sunday)}",
        "upcoming": [day_row(today + timedelta(days=i), today) for i in range(UPCOMING_DAYS)],
    }


# --- Phrase resolver -------------------------------------------------------

_ORD = r"(?:st|nd|rd|th)?"
_MONTH_RE = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_TIME_RE = re.compile(
    r"\b(?:at\s+)?(?:(?P<noon>noon|midday)|(?P<midnight>midnight)"
    r"|(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?)?)\s*$"
)


def _month_index(token: str) -> int:
    key = token.lower().rstrip(".")[:3]
    for index, full in enumerate(MONTHS_FULL):
        if full.startswith(key):
            return index + 1
    raise ValueError(f"unknown month {token!r}")


def _split_time(text: str) -> tuple[str, dict[str, Any] | None]:
    """Peel a trailing time off the phrase. Returns (rest, time info or None)."""
    match = _TIME_RE.search(text)
    if not match:
        return text, None
    rest = text[: match.start()].strip().rstrip(",")
    if match.group("noon"):
        return rest, {"hour": 12, "minute": 0, "ambiguous": False}
    if match.group("midnight"):
        return rest, {"hour": 0, "minute": 0, "ambiguous": False}
    hour = int(match.group("h"))
    minute = int(match.group("m") or 0)
    ampm = (match.group("ampm") or "").replace(".", "")
    # A bare number with nothing before it ("5") is not a time on its own unless "at" was said.
    said_at = text[match.start():].lstrip().startswith("at")
    if not ampm and not match.group("m") and not said_at:
        return text, None
    if minute > 59 or hour > 23 or (ampm and not 1 <= hour <= 12):
        raise ValueError(f"not a valid time: {text[match.start():].strip()!r}")
    if ampm == "pm" and hour != 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    ambiguous = not ampm and 1 <= hour <= 12 and not match.group("m")
    if not ampm and match.group("m") and 1 <= hour <= 11:
        # "5:30" without am/pm could be morning or evening.
        ambiguous = True
    return rest, {"hour": hour, "minute": minute, "ambiguous": ambiguous}


def _resolve_day(text: str, today: date) -> tuple[list[date], str | None]:
    """Return candidate dates for the day part and an optional note."""
    t = re.sub(r"^(on|by|for|this coming)\s+", "", text.strip())
    if t in ("", "today", "tonight", "this evening", "this morning", "this afternoon"):
        return [today], None
    if t in ("tomorrow", "tmrw", "tomorrow morning", "tomorrow evening", "tomorrow night"):
        return [today + timedelta(days=1)], None
    if t in ("day after tomorrow", "the day after tomorrow", "overmorrow"):
        return [today + timedelta(days=2)], None
    if t in ("yesterday",):
        return [today - timedelta(days=1)], None
    t = re.sub(r"\s+(morning|afternoon|evening|night)$", "", t)
    if t in ("tomorrow", "tmrw"):
        return [today + timedelta(days=1)], None

    m = re.fullmatch(r"in\s+(\d+|a|an|one|two|three)\s+(day|days|week|weeks)", t)
    if m:
        words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}
        n = words.get(m.group(1)) or int(m.group(1))
        step = 7 if m.group(2).startswith("week") else 1
        return [today + timedelta(days=n * step)], None

    if t in ("next week",):
        monday = week_bounds(today)[0] + timedelta(days=7)
        return [monday], "next week read as its Monday"
    if t in ("this weekend", "weekend", "the weekend"):
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        return [sat], "weekend read as Saturday"
    if t in ("next weekend",):
        sat = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
        sat_next = sat + timedelta(days=7)
        return [sat, sat_next], None

    m = re.fullmatch(r"(?:(this|coming|next|the following)\s+)?([a-z]+)\.?", t)
    if m:
        try:
            wd = weekday_index(m.group(2))
        except ValueError:
            wd = None
        if wd is not None:
            qualifier = m.group(1)
            ahead = (wd - today.weekday()) % 7
            coming = today + timedelta(days=ahead or 7)
            if qualifier in (None, "this", "coming"):
                if ahead == 0:
                    # "Friday" said on a Friday: today or a week out.
                    return [today, today + timedelta(days=7)], None
                return [coming], None
            # "next Friday": the coming one, or the one in next calendar week. Ask when they differ.
            next_week = week_bounds(today)[0] + timedelta(days=7 + wd)
            options = sorted({coming, next_week})
            return options, None

    # "Friday 7 Nov": a weekday plus a date. If they disagree, offer both and say why.
    m = re.fullmatch(r"([a-z]+)\.?,?\s+(?:the\s+)?(.+)", t)
    if m:
        try:
            wd = weekday_index(m.group(1))
        except ValueError:
            wd = None
        if wd is not None:
            dates, note = _resolve_day(m.group(2), today)
            if len(dates) == 1 and dates[0].weekday() != wd:
                stated = dates[0]
                after = stated + timedelta(days=(wd - stated.weekday()) % 7)
                before = after - timedelta(days=7)
                nearest = before if (stated - before) < (after - stated) else after
                mismatch = (
                    f"{describe_day(stated)} is a {WEEKDAYS_FULL[stated.weekday()]}, "
                    f"not a {WEEKDAYS_FULL[wd]}"
                )
                return sorted({stated, nearest}), mismatch
            return dates, note

    # "the 6th": this month, or next month if that day has passed.
    m = re.fullmatch(rf"(?:the\s+)?(\d{{1,2}}){_ORD}", t)
    if m and (t.startswith("the") or not t.isdigit()):
        day_n = int(m.group(1))
        year, month = today.year, today.month
        for _ in range(3):
            try:
                cand = date(year, month, day_n)
            except ValueError:
                cand = None
            if cand and cand >= today:
                return [cand], f"read as {MONTHS[month - 1]}"
            month += 1
            if month > 12:
                month, year = 1, year + 1
        raise ValueError(f"not a real calendar date: {text!r}")

    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return [parse_day(t)], None

    m = re.fullmatch(rf"(\d{{1,2}}){_ORD}\s+(?:of\s+)?{_MONTH_RE}(?:,?\s+(\d{{4}}))?", t) or None
    month_first = False
    if not m:
        m = re.fullmatch(rf"{_MONTH_RE}\s+(\d{{1,2}}){_ORD}(?:,?\s+(\d{{4}}))?", t)
        month_first = bool(m)
    if m:
        if month_first:
            month_tok, day_tok, year_tok = m.group(1), m.group(2), m.group(3)
        else:
            day_tok, month_tok, year_tok = m.group(1), m.group(2), m.group(3)
        month = _month_index(month_tok)
        day_n = int(day_tok)
        note = None
        if year_tok:
            year = int(year_tok)
        else:
            year = today.year
            try:
                if date(year, month, day_n) < today:
                    year += 1
                    note = f"no year given and that day has passed, so read as {year}"
            except ValueError:
                pass
        try:
            return [date(year, month, day_n)], note
        except ValueError as exc:
            raise ValueError(f"not a real calendar date: {text!r}") from exc

    raise ValueError(f"could not read a date from {text!r}")


def resolve(text: str, now: datetime | None = None) -> dict[str, Any]:
    """Turn 'next friday 5pm', 'tomorrow at 9:30', '6 Nov' into exact local candidates.

    `ambiguous` is true when more than one date fits, or when a time lacks am/pm.
    The caller must ask the person before acting on an ambiguous result.
    """
    n = to_local(now or now_local())
    today = n.date()
    raw = (text or "").strip()
    phrase = re.sub(r"\s+", " ", raw.lower()).strip().rstrip("?.!")
    relative = re.fullmatch(r"in\s+(\d+|a|an|one|two|three)\s+(minute|minutes|hour|hours)", phrase)
    if relative:
        words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}
        amount = words.get(relative.group(1)) or int(relative.group(1))
        step = timedelta(minutes=amount) if relative.group(2).startswith("min") else timedelta(hours=amount)
        at = add_elapsed(n, step)
        return {
            "input": raw,
            "today": describe_day(today),
            "now": describe(n),
            "ambiguous": False,
            "candidates": [{
                "date": at.date().isoformat(),
                "weekday": WEEKDAYS_FULL[at.weekday()],
                "described": describe_day(at),
                "days_from_today": (at.date() - today).days,
                "at": at.isoformat(timespec="seconds"),
                "at_described": describe(at),
                "past": False,
            }],
        }
    rest, time_info = _split_time(phrase)
    days, note = _resolve_day(rest, today)

    candidates: list[dict[str, Any]] = []
    for day in days:
        row: dict[str, Any] = {
            "date": day.isoformat(),
            "weekday": WEEKDAYS_FULL[day.weekday()],
            "described": describe_day(day),
            "days_from_today": (day - today).days,
        }
        if time_info is not None:
            hours = [time_info["hour"]]
            if time_info["ambiguous"]:
                hours = sorted({time_info["hour"] % 12, time_info["hour"] % 12 + 12})
                if time_info["hour"] == 12:
                    hours = [12]
            for hour in hours:
                at, note_at = localize(datetime(day.year, day.month, day.day, hour, time_info["minute"]))
                timed = dict(row)
                timed["at"] = at.isoformat(timespec="seconds")
                timed["at_described"] = describe(at)
                timed["past"] = elapsed(at, n) < timedelta(0)
                if note_at:
                    timed["note"] = note_at
                candidates.append(timed)
        else:
            row["past"] = day < today
            candidates.append(row)

    ambiguous = len(candidates) > 1
    payload: dict[str, Any] = {
        "input": raw,
        "today": describe_day(today),
        "now": describe(n),
        "ambiguous": ambiguous,
        "candidates": candidates,
    }
    if note:
        payload["note"] = note
    if ambiguous:
        labels = [c.get("at_described") or c["described"] for c in candidates]
        payload["ask"] = " or ".join(labels) + "?"
    if any(c["past"] for c in candidates):
        payload["warning"] = "a candidate is in the past"
    return payload
