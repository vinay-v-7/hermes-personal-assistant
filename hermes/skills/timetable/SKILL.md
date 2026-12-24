---
name: timetable
description: Turn a request into a weekly or daily timetable, save it under workspace/timetables/, show it in Telegram, and create a reminder per block if asked.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, timetable]
    category: productivity
    requires_toolsets: [terminal, cron]
---

# Timetable

Save this person's timetables through `timetable.py`. The JSON under `workspace/timetables/` is the master. Markdown next to it is rendered from JSON on every write. Always list through the CLI before answering. Never answer a timetable from conversation memory.

Never read or write another profile's timetables.

```
python ../scripts/timetable.py list --from 2026-12-14 --to 2026-12-20
python ../scripts/timetable.py add --date 2026-12-16 --start 09:00 --end 11:00 --title "Deep work" --notes "Library" --scope personal
python ../scripts/timetable.py update --id b-... --start 10:00
python ../scripts/timetable.py delete --id b-...
python ../scripts/timetable.py import-md --all
```

Blocks also become calendar events on the scope's calendar (ask if personal vs professional is unclear). Weekly repeat uses `FREQ=WEEKLY`. Do not invent HH:MM from phrases like "9am"; ask or leave unparsed on import.

## Dates

Run `python ../scripts/when.py now` before building a timetable. Take every day name and date in the table from its `upcoming` list and `this_week` range. Never pair a weekday with a date yourself. A weekly file is named after that week's Monday from `this_week` (or the Monday of the week the person asked for, via `when.py resolve`). Pass `--weekday` on each `calendartool.py create` so a block cannot land on the wrong day.

## Table

Use a markdown table. Columns: day or date, start, end, block, notes.

Show the table in Telegram after saving. Telegram wraps wide tables; keep cell text short.

## Reminders

Only if the person asks. One one-shot or recurring cron per block, in this profile, delivering to the current chat. Store the cron ids at the bottom of the file as a list.

## Example

```markdown
# Week of 2026-11-03

| Day | Start | End | Block | Notes |
|-----|-------|-----|-------|-------|
| Mon | 09:00 | 11:00 | Deep work | Library |
```
