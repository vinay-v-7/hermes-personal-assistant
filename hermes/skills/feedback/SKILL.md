---
name: feedback
description: Log a bug, issue, suggestion, or improvement to this week's feedback log. Slash command /feedback.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [feedback]
    category: productivity
    requires_toolsets: [terminal]
---

# Feedback

Classify the type from context as `bug`, `issue`, `suggestion`, or `improvement`. If it is unclear, ask one short question. Then write the person's words to a temp file and run:

```
python ../scripts/feedback.py add --type bug --title "Reminder fired at the wrong time" --area "tasks / reminders" --text-file workspace/feedback/latest.txt
```

Acknowledge briefly, matched to type ("Logged the feedback." / "Issue raised.").

Do not try to fix the product in this turn unless they also asked for a fix. Entries are saved in the feedback folder in the assistant's Hermes home. Nothing in the product changes from here.
