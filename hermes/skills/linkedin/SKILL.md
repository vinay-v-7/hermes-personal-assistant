---
name: linkedin
description: Orchestrate the LinkedIn (and Medium, where the writing list includes it) writing pipeline for this profile. Topics, research, draft, audit, plan, hook, and repurpose. Never auto-post. First drafts skip unslop; finalize runs it once via docdesk.
version: 1.1.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [linkedin, writing, overflow, medium]
    category: productivity
    requires_toolsets: [terminal]
---

# LinkedIn

Orchestration for writing work on this profile only. Workspace state is never shared with the other person.

Weekly shortlist: every Monday at the time set in settings, in the person's time zone, or any time via `/linkedin topics`. After a draft, a posting reminder is set for the day and time set in settings. Nothing posts; the person posts by hand.

## Commands

| Command | Action |
|---------|--------|
| `/linkedin topics` | `python ../scripts/topics.py suggest`. Overflow ask-lane `kind=topics`. Numbered shortlist with a suggested format. |
| Reply `N` or `N as post\|article\|medium` | Right after a shortlist: `python ../scripts/topics.py pick N [--format F]`. Research then draft chained. |
| `/linkedin write <topic> [as post\|article\|medium]` | `python ../scripts/topics.py pick --topic "..." [--format F]`. Same chain without a shortlist. |
| `/linkedin idea <text>` | `python ../scripts/topics.py idea add "..."` |
| `/linkedin ideas` | `python ../scripts/topics.py idea list` |
| `show it` / `send inline` | `python ../scripts/docdesk.py show [--doc ID\|latest]`. Or `topics.py inline --job <id>` (delegates to docdesk). |
| `/linkedin research <topic>` | Overflow `--kind research`. Always saves under `workspace/research/` (and `LAST.md`). |
| `/linkedin draft [channel]` | Overflow writing kind from the newest research file. Channel: `post` → `post-draft` (default), `blog` / `article` → `article`, `caption` → `post-draft`. |
| `/linkedin audit` | Run the `linkedin-post-audit` skill on the latest draft under `workspace/writing/`. Detection only. No rewrite. |
| `/linkedin hook` | Run `linkedin-hook-extractor` on pasted post text. |
| `/linkedin plan [days]` | Run `linkedin-content-planner`. Default 7 days. |
| `/linkedin repurpose <source>` | Overflow `--kind post-draft` with repurpose framing from the named source. |

Supporting pack skills (structure only; never the pack humanizer): `linkedin-post-writer`, `linkedin-hook-extractor`, `linkedin-post-audit`, `linkedin-comment-drafter`, `linkedin-repurposer`, `linkedin-content-planner`, `linkedin-interviewer`.

## Topic and write routing

Topic selection, pick, and ideas go through `topics.py`. Showing and editing long drafts go through `docdesk.py`.

```
python ../scripts/topics.py suggest
python ../scripts/topics.py pick 2 --format medium
python ../scripts/topics.py pick --topic "My own idea" --format post
python ../scripts/topics.py idea add "Note this for later"
python ../scripts/topics.py idea list
python ../scripts/docdesk.py show --doc latest
python ../scripts/topics.py inline --job <job-id>
```

Format aliases: `post` → LinkedIn post, `article` / `blog` → LinkedIn article, `medium` → Medium.

**Medium needs `medium` in the person's writing list in settings.** Without it, any Medium request replies exactly: `Medium is not set up yet for this profile.`

### Progress check

For a general progress check (for example, "where are we on my articles?"), look at saved docs and writing jobs before answering:

1. Run `python ../scripts/docdesk.py list --limit 100`. Report article-length documents (`kind` `article`) separately from short posts (`post-draft`), and leave `research` and `unslop` records out of the piece count. Take the saved state and last update from the returned records.
2. Run `python ../scripts/overflow.py status --brief` and use only the `article` and `post-draft` jobs. `--brief` leaves out the prompts. Never paste the raw output into the chat.
3. Treat `docdesk.py list` as the source for what is saved. A failed job can sit beside a saved draft, so report both. A draft is not finalized or posted. Posting reminders and tasks are created only at finalize, and nothing posts by itself.
4. If asked to show a saved piece, use `docdesk.py show`. Never use a summary instead. If asked how one job is going, run `python ../scripts/overflow.py status --brief --job <id>` and report its state.

## Draft and research routing

Writing and research always go through overflow. Do not run `claude` or `agent` yourself.

```
python ../scripts/overflow.py submit --tool claude --kind research --prompt-file workspace/overflow/prompt.txt --followup "Shall I draft this as a LinkedIn post?"
python ../scripts/overflow.py submit --tool claude --kind post-draft --prompt-file workspace/research/LAST.md
python ../scripts/overflow.py submit --tool claude --kind article --prompt-file workspace/research/LAST.md
```

For `/linkedin draft`, read the newest research file in this profile's `workspace/research/` unless the person names another. Prefer `LAST.md` when present. Put the channel in the prompt. `/linkedin draft blog` routes to `--kind article`. Sources from the research file must appear verbatim in the draft.

For `/linkedin repurpose`, write a prompt that names the source and asks for a native LinkedIn post, then submit `--kind post-draft`.

## Delivery on Telegram

- LinkedIn post, article, and Medium: docdesk registers the piece and sends numbered chunks plus an editable HTML file. Edits go through docdesk (`edit` / `import` / `revise`). Unslop runs once on `finalize`.
- Posting reminder + task `Post on LinkedIn|Medium: <title>` are set on finalize, not on the first draft.
- Use the docdesk skill. Never summarise a saved piece in chat.

## Rules

- Prefer `/linkedin topics` or `/linkedin write` over a bare research → draft when the person wants a finished piece.
- No auto-posting ever. Drafts stay in the person's workspace and are shown through docdesk. The person posts by hand.
- The pack's humanizer is never called. First drafts skip unslop; `finalize` runs it once.
- Sources from the research file must appear verbatim in the draft.
- Plain prose. No em dashes.
- Both profiles use this skill. Workspace state (`writing/topics.json`, shortlists, research) is never shared across profiles.
- Do not pass `--force`, `--yolo`, `--dangerously-skip-permissions`, or `--lane`
