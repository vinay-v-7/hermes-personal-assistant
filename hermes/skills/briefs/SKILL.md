---
name: briefs
description: On-demand day, week, or evening brief. Calendar, reminders, tasks, needs-reply mail, and recent notes. The 11:00 and 19:00 runs are scheduled separately.
version: 1.1.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, briefs]
    category: productivity
    requires_toolsets: [terminal]
---

# Briefs

For "what does my day look like" or "what's on today", run:

```
python ../scripts/brief.py full
```

For "this week":

```
python ../scripts/brief.py week
```

For an evening check of overdue tasks, tasks due today, and today's reminders:

```
python ../scripts/brief.py evening
```

The full and week scripts check both mailboxes for the last 2 days (and upsert needs-reply tasks), then send calendar, reminders, tasks (overdue, today, open, high priority first), needs reply, and notes changed in the last 24 hours or dated today. Evening skips mail and the calendar.

Each brief carries its own date in the heading ("Today · <name> · Tue 3 Nov 2026") and a weekday on every calendar and task line. Headings and chat use the names set in settings, never the folder names `person1` or `person2`. When you talk about it, use the names as written in the brief. Do not convert a date to a weekday yourself. For a single other day ("what's on Friday"), resolve it with `python ../scripts/when.py resolve`, then run `python ../scripts/calendartool.py list --mailbox both --from DATE --to DATE` and `python ../scripts/tasks.py list --open --date DATE`.

Do not assemble this by hand from memory. If the output is long it is registered with docdesk and sent as numbered chunks plus an editable HTML file. The 11:00 scheduled brief uses `full`. The 19:00 scheduled check uses `evening` for both people.
