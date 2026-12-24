---
name: docdesk
description: Deliver, edit, import, revise, and finalize long saved pieces on Telegram. Always use this to show an article, research note, or draft. Never summarise a saved piece in chat.
version: 1.0.0
platforms: [linux, macos, windows]
required_environment_variables:
  - name: TELEGRAM_BOT_TOKEN
    prompt: This profile's Telegram bot token
    required_for: delivery
  - name: TELEGRAM_HOME_CHANNEL
    prompt: Home chat id from /sethome
    required_for: delivery
metadata:
  hermes:
    tags: [writing, telegram, overflow]
    category: productivity
    requires_toolsets: [terminal]
---

# Document desk

Long content is delivered by script, not by pasting a summary. The person is on a phone. Never point them at a workspace `.md` path.

Terminal cwd is this profile's `workspace/`. Prefer `python ../scripts/docdesk.py`.

## Commands

| Intent | Command |
|--------|---------|
| List recent pieces | `python ../scripts/docdesk.py list [--limit 10]` |
| Show a piece (chunks + editable HTML) | `python ../scripts/docdesk.py show [--doc ID\|latest] [--version N]` |
| Exact paragraph swap | Write the new paragraph to `docs/inbox.txt`, then `python ../scripts/docdesk.py edit --doc ID --para N --text-file docs/inbox.txt` |
| Notes-only revise | Write notes to `docs/inbox.txt`, then `python ../scripts/docdesk.py revise --doc ID --notes-file docs/inbox.txt` |
| Import an edited HTML download | Inbound files arrive as a cached path. `python ../scripts/docdesk.py import --file <cached-path>` (marker matches the doc; `--doc` only if no marker) |
| Finalize (unslop once) | `python ../scripts/docdesk.py finalize --doc ID` |
| Rescue stranded files | `python ../scripts/docdesk.py adopt --scan` or `adopt --file <path>` |

## When to use

- "Show me the article", "send it again", "the research", "that draft": run `show`. Never paste a summary or snippet instead.
- `¶N: …` or "change paragraph N": `edit`.
- "Make the intro shorter", free-form notes: `revise`.
- They share back the editor download: `import`.
- "Finalize", "it's ready", "final version": `finalize`. Unslop runs once here for posts, articles, and Medium. Email uses `mailtool.py polish` instead (unslop once on the Gmail draft).

## Delivery result

`show` prints JSON. Only say something was sent when `"sent": true` in this turn.

If `"sent": false`, put the returned `fallback_media` on its own line as:

```
MEDIA:"<absolute path>"
```

so the Hermes gateway attaches it, and say delivery had a problem.

## Never

- Never summarise a saved piece in place of `show`
- Never claim it was already sent
- Never point the person at a file path or workspace `.md`
- Do not open the other profile's `docs/`
