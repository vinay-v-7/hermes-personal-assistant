---
name: tasks
description: Add, list, find, and complete this person's tasks through tasks.py. Confirm relative times. Never edit tasks.json by hand. Never answer from memory.
version: 2.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, tasks]
    category: productivity
    requires_toolsets: [terminal, cron]
---

# Tasks

Store this person's tasks in `workspace/tasks.json` only, and only through `tasks.py`. Do not use the Hermes Kanban board. Never read or write another profile's `tasks.json`. Email-desk `check` and `followup-add` also write this file.

The terminal working directory is this profile's `workspace/`. Prefer:

```
python ../scripts/tasks.py
```

After sync, `python scripts/tasks.py` also works. The script picks the profile from its own path. Do not pass a profile name. Do not edit `tasks.json` by hand. Do not answer a list, a due date, or a "done" from conversation memory.

## Read before acting

Every add, list, find, or done starts with `tasks.py`. Never work out a date or weekday yourself. Free models get this wrong, so the scripts do it.

```
python ../scripts/when.py now
python ../scripts/when.py resolve --text "next friday 5pm"
python ../scripts/tasks.py list --open
python ../scripts/tasks.py find --text "bank"
```

`when.py now` gives today, this week, and the next 14 days with their weekdays. `when.py resolve` turns the person's words into exact dates. `tasks.py now` still works and prints the same as `when.py now`.

For a request to show pending or current tasks, run `python ../scripts/tasks.py list --open` and use only the returned rows. `--open` means not marked done, not "due in the future", so include overdue open tasks too. Count the returned rows for any total. Before calling any task overdue or upcoming, run `python ../scripts/when.py now` in the same turn and compare its date to the task's `due` or `at`. Never infer overdue status from chat timestamps, saved conversation context, or the host's remembered date. Use each row's `due_described` or `at_described` verbatim when naming dates.

## Times and scope

1. Run `when.py resolve --text "<the person's words>"`. Use its `date` and `at` values exactly. Do not adjust them.
2. If it returns `ambiguous: true`, ask with its `ask` line and wait. If it has a `note` (for example "Sat 7 Nov 2026 is a Saturday, not a Friday"), tell the person and ask which they meant.
3. If the input was relative ("Friday", "at 5", "tomorrow"), confirm once with the exact day from `described` or `at_described` before creating anything: "Fri 6 Nov at 17:00?"
4. If personal or professional scope cannot be inferred, ask. Never pick a silent default.
5. `add` rejects times in the past, times without a timezone, a `--due` that is not `YYYY-MM-DD` or is in the past, and a `--due` on a different day from `--at`. Use ISO-8601 with the person's own offset (the examples use +00:00).
6. When the person named a weekday, pass it with `--weekday` (for example `--weekday fri`). The script refuses a date that falls on another day. If it refuses, run `when.py resolve` again; never pick a date by hand.
7. Tell the person the day from the reply's `at_described` or `due_described`, not from your own reasoning.

```
python ../scripts/tasks.py add --title "Call the bank" --scope personal --due 2026-11-06 --at 2026-11-06T17:00:00+00:00 --weekday fri --priority high
```

Dates in these examples are samples. Always take real dates from `when.py`.

Moving a reminder with `update --at` also moves its due date to the same day.

## After add

1. If the task has `--at`, add with `--remind` so `tasks.py` queues the cron-outbox reminder and stores `reminder` as `outbox:task-ID`. Do not create a Hermes cron by hand for new reminders.
2. Create a calendar event (see the calendar skill). A reminder is a timed event. A dated task is an event. Undated tasks stay off the calendar.
3. Store the event id: `python ../scripts/tasks.py update --id ID --calendar-event-id EVENT_ID`

```
python ../scripts/tasks.py add --title "Call the bank" --scope personal --due 2026-11-06 --at 2026-11-06T17:00:00+00:00 --weekday fri --priority high --remind
```

## Done

Use `find` with the conversation context.

- One clear match: close it with `python ../scripts/tasks.py done --id ID` and confirm.
- Not clear: list the numbered candidates and ask.
- A row with `shared_id` also notifies the other person. `done` already triggers that.

Rows are deleted only through the cleanup flow after a yes. A later email check must not reopen a done row.

## File shape

Older rows may omit the new fields. New rows may include `source` (`manual` / `email` / `handoff`), `scope`, `priority`, `at`, `calendar_event_id`, `shared_id`, and `from`.
