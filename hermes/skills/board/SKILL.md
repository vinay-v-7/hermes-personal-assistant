---
name: board
description: Open the visual board Mini App or manage the shared board in text via board.py.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, board]
    category: productivity
    requires_toolsets: [terminal]
---

# Board

Each person has a private visual board (Telegram Mini App) plus one shared board space. The computer serves it over Tailscale only. Nothing uses Funnel. The Brief tab shows that morning's digest from the profile's own `workspace/digest/brief.json` (today only; otherwise "Today's brief arrives at 06:30.").

Never read another profile's workspace. Shared items live only in the shared board file in the Hermes home and are applied by each profile's own `board.py reconcile`.

## Open the board

If the person says "/board" or "open my board":

1. Reply: Tap Board at the bottom of this chat.
2. Also print the URL from:

```
python ../scripts/board.py url
```

Do not invent a URL. Do not put tokens in the message.

## Shared board in text

```
python ../scripts/board.py shared list
python ../scripts/board.py shared add --kind task --title "Buy milk" --assignee person1
python ../scripts/board.py shared done --id s-...
python ../scripts/board.py shared delete --id s-...
```

Assignee is `person1`, `person2`, or `both`. Kind is `task`, `reminder`, `note`, `list`, `block`, or `event`.

Private tasks, notes, lists and timetables stay on their own CLIs (`tasks.py`, `notes.py`, `lists.py`, `timetable.py`).
