---
name: overflow
description: Queue an ask-only Claude Code or Cursor CLI job for heavy research, long articles, or local-project questions. One job at a time. Never pass write or force flags.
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

# Overflow

The assistant's own brain stays on its configured provider. Use this skill when the work is heavy research synthesis, a long or finished article, or a question about an allowlisted local project.

Call only `python scripts/overflow.py`. The script picks the profile from its own path. There is no `--profile` flag.

## Routing

- Local project in an allowlisted folder: `--tool cursor`
- Research, articles, prose: `--tool claude`
- If the person names a CLI, use that one

For research, meeting briefs, agendas, decision docs, tool comparisons, and post drafts, use the research skill (`--kind`). This skill is the generic overflow path.

Terminal cwd is already `workspace/`. Write the prompt under `overflow/` (not `workspace/overflow/`), then submit.

```
python ../scripts/overflow.py submit --tool claude --prompt-file overflow/prompt.txt
python ../scripts/overflow.py submit --tool claude --kind research --prompt-file overflow/prompt.txt --followup "Shall I draft this as a blog post or social caption?"
python ../scripts/overflow.py submit --tool cursor --prompt-file overflow/prompt.txt --workspace "<a folder listed in overflow_allowlist.txt>"
python ../scripts/overflow.py status
python ../scripts/overflow.py status --job JOB_ID
python ../scripts/overflow.py status --brief
```

`--brief` leaves out the prompts. Use it when you only need the state. Never run `compact`: the context keeper runs it by itself when a chat is saved.

Do not pass `--lane`. The scrape lane is only created by `digest.py`.

A research run takes minutes. `submit` returns in seconds with a job id and queue position. Tell the person "queued" or "another overflow job is running, yours is next".

## Never

- Do not run `claude` or `agent` yourself
- Do not pass `--force`, `--yolo`, or `--dangerously-skip-permissions`
- Do not ask the wrapper to write files. Unattended writes are never allowed
- Do not file a job for the other person

## After submit

The worker delivers via docdesk (chunks + editable HTML for long results). To show a saved piece again, use the docdesk skill. Check `status` if they ask how a job is going.
