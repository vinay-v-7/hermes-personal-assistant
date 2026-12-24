---
name: research
description: Queue overflow research, meeting briefs, agendas, decision docs, tool comparisons, and post drafts. Always through overflow.py submit with a kind. Never scrape ad hoc.
version: 1.0.0
platforms: [linux, macos, windows]
required_environment_variables:
  - name: TELEGRAM_BOT_TOKEN
    prompt: This profile's Telegram bot token
    required_for: result delivery
  - name: TELEGRAM_HOME_CHANNEL
    prompt: Home chat id from /sethome
    required_for: result delivery
metadata:
  hermes:
    tags: [overflow, research]
    category: productivity
    requires_toolsets: [terminal]
---

# Research

Everything goes through `overflow.py submit --tool claude --kind ...`. Do not run `claude` yourself. Do not pass `--lane`. The scrape lane is only for the 06:30 digest.

Write the prompt to a file in this profile's workspace, then submit. Pick the kind, and pass `--followup` in this person's voice.

| Kind | Use when |
|------|----------|
| `research` | Lookup or deep topic. Follow-up: "Shall I draft this as a blog post or social caption?" |
| `post-draft` | Blog, LinkedIn, or Instagram caption from a saved research file (writing pipeline) |
| `email-draft` | Reply-ready email. Prefer `mailtool.py compose` / `revise` (saves straight to Drafts). Unslop once via `mailtool.py polish` |
| `essay` | First-person essay in the person's voice (writing pipeline) |
| `article` | Blog or newsletter article (writing pipeline) |
| `unslop` | Person's own text for a Cursor unslop pass only |
| `meeting-brief` | Context, people, questions. Pull the calendar event first if the meeting is on the calendar |
| `agenda` | Goal, timed blocks, decisions, pre-reads |
| `decision` | DACI, ADR, or build vs buy. Saved under `workspace/decisions/` |
| `tools` | 3 to 5 candidates, category winners, final verdict |

Every writing request (email, essay, article, social post) goes through a writing kind above, never the brain's own prose as final.

```
python ../scripts/overflow.py submit --tool claude --kind research --prompt-file workspace/overflow/prompt.txt --followup "Shall I draft this as a blog post or social caption?"
python ../scripts/overflow.py status --job JOB_ID
```

A run takes minutes. `submit` returns in seconds. Tell the person "queued" or "another overflow job is running, yours is next".

## Follow-ups

When they reply to a result ("draft it", "shorter"), use docdesk (`show` / `revise`) or pass the saved research text into the next overflow job. Do not invent a second copy.

Research delivery: first paragraph plus an editable HTML file via docdesk. "Show it" runs `python ../scripts/docdesk.py show` for the full numbered chunks. Never reply with only "Research done."

## Never

- Do not pass `--force`, `--yolo`, `--dangerously-skip-permissions`, or `--lane`
- Do not file a job for the other person
- Do not skip citations. Every kind requires sources (URL, or title plus section)
