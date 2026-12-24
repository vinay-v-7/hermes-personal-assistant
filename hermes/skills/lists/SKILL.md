---
name: lists
description: Private checklists through lists.py under workspace/lists.json. Use for shopping and other item lists.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [life-os, lists]
    category: productivity
    requires_toolsets: [terminal]
---

# Lists

Store this person's lists in `workspace/lists.json` only through `lists.py`. Never edit the file by hand. Never read another profile's lists. Shared shopping lists belong on the shared board (`board.py shared`).

```
python ../scripts/lists.py list
python ../scripts/lists.py add-list --title "Groceries"
python ../scripts/lists.py add-item --list-id l-... --text "Milk"
python ../scripts/lists.py check --list-id l-... --item-id i-...
python ../scripts/lists.py uncheck --list-id l-... --item-id i-...
```

Always list before answering from memory. Lists are deleted only after a yes (cleanup or board confirm).
