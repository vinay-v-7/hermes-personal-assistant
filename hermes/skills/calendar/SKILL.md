---
name: calendar
description: Create and list Google Calendar events for this person's personal or professional mailbox. Reminders and dated tasks only. Never invite anyone. Never delete events.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, calendar]
    category: productivity
    requires_toolsets: [terminal]
---

# Calendar

Call only `python ../scripts/calendartool.py` (or `python scripts/calendartool.py` after sync). The script picks the profile from its own path.

Routing: personal scope to the personal calendar, professional to the professional calendar. If scope is unclear, ask. Never pick a silent default.

Each reminder becomes a timed event. Each dated task becomes an event. Timetable blocks, shared board events, and board-created events also land on calendars. Undated tasks and notes stay off the calendar. After creating an event, store `calendar_event_id` on the task with `tasks.py update`. When a task is marked done, run `mark-done` on that event. `mark-done` prefixes the title with "Done: ". Soft cancel (board delete) uses `Cancelled: `. Never delete the Google event.

## Dates

Never work out a date or a weekday yourself. Run `python ../scripts/when.py resolve --text "<the person's words>"` and use its `date` or `at` exactly. If it returns `ambiguous: true`, ask with its `ask` line. `python ../scripts/when.py now` lists today and the next 14 days with weekdays. When the person named a weekday, pass `--weekday` (for example `--weekday fri`); the script refuses a date on another day. Tell the person the day from the reply's `when` field, not from your own reasoning. Dates in the examples below are samples.

## Commands

The offset in these examples is a placeholder. Use the person's own offset from `when.py`.

```
python ../scripts/calendartool.py create --mailbox personal --title "Call the bank" --start 2026-11-06T17:00:00+00:00 --weekday fri
python ../scripts/calendartool.py create --mailbox professional --title "Site visit" --all-day 2026-11-07
python ../scripts/calendartool.py list --mailbox both --from 2026-11-06 --to 2026-11-07
python ../scripts/calendartool.py mark-done --mailbox personal --event-id EVENT_ID
python ../scripts/calendartool.py update --mailbox personal --event-id EVENT_ID --title "Call the bank (moved)"
```

`list` gives each event a `when` such as "Fri 6 Nov 2026, 17:00", already in the person's time zone. Read days from it, not from the raw `start` field. `--from` and `--to` are inclusive `YYYY-MM-DD` days; for "this week" take the range from `when.py now`.

Weekly timetable blocks use `--rrule` (see the timetable skill). Default calendar pop-ups stay on. Do not set attendees. The script never emails anyone.

## Auth

A missing or expired token returns `{"error":"auth_needed","mailbox":...}`. Tell the person to run this once from this profile's scripts folder, then continue with other work:

```
python scripts/calendartool.py auth --mailbox personal
python scripts/calendartool.py auth --mailbox professional
```

Do not open the other person's calendars. Do not delete events. Shared board events are copied onto each assignee's personal calendar by that person's own reconcile, with no attendees.
