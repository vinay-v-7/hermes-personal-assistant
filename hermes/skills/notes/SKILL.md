---
name: notes
description: Add, list, search, and show notes for this person only through notes.py as dated markdown files under workspace/notes. Use for lasting notes. Keep MEMORY.md for durable facts only.
version: 2.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, notes]
    category: productivity
    requires_toolsets: [terminal]
---

# Notes

This person's notes live in `workspace/notes/` as markdown files, only through `notes.py`. Built-in `MEMORY.md` / `USER.md` stay small (about 2,200 / 1,375 characters). Put durable facts there. Everything else is a note file.

Never read or write another profile's workspace.

```
python ../scripts/notes.py list
python ../scripts/notes.py show --id 2026-12-15-slug
python ../scripts/notes.py add --title "Short title" --body "Body in plain prose."
python ../scripts/notes.py update --id 2026-12-15-slug --body "Updated body."
python ../scripts/notes.py search --text "keyword"
```

Always list or search on disk before answering. Never answer from conversation memory. Note files are deleted only through the cleanup flow or the board after a yes.
