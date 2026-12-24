---
name: unslop
description: Queue the person's own text for a Cursor unslop pass through overflow kind unslop. Thin wrapper only. Not a port of the unslop rules.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [writing, overflow]
    category: productivity
    requires_toolsets: [terminal]
---

# Unslop

For `/unslop <text>` or "unslop this", write the person's text to a file under this profile's workspace and submit overflow kind `unslop`. Do not rewrite it yourself.

```
python ../scripts/overflow.py submit --tool claude --kind unslop --prompt-file workspace/overflow/unslop-input.txt
```

Tell them it will take a couple of minutes. Drafts and finals stay under this profile's `workspace/writing/`. Do not file a job for the other person.
