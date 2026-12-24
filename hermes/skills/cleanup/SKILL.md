---
name: cleanup
description: Confirm and apply the weekly stale cleanup list for this profile only. Never delete from memory. Never touch the other profile.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, cleanup]
    category: productivity
    requires_toolsets: [terminal]
---

# Cleanup

Sunday 10:00 runs `cleanup.py scan` for this profile. It may auto-delete completed tasks and reminders older than 60 days, then ask about stale open items and notes.

When the person replies about the cleanup list:

1. Run `python ../scripts/cleanup.py pending`.
2. Read back the exact titles that would be deleted and wait for an explicit yes.
3. Run apply, for example:

```
python ../scripts/cleanup.py apply --delete 1,3 --keep-rest
```

Never delete from conversation memory. Never open or change the other profile. Calendar events are never deleted; if a deleted task had an event id, mention the orphaned title so the person can clear it in Calendar if they want.

Open items are never deleted without a yes. Kept items stay quiet until another full stale window passes.
