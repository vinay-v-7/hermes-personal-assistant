# Architecture

## Parts
- **Hermes Agent** runs the bot in Telegram and calls the skills. Each person has their own Hermes profile.
- **Skills** (`hermes/skills/`) describe what the assistant can do, one folder per skill. They call the scripts in each profile.
- **Runtime scripts** (`scripts/runtime/`) hold the tasks, reminders, notes, lists, digest, mail, calendar and board code. Setup copies them into each profile.
- **Board** is a small web app served from `127.0.0.1`. Telegram signs the user in. `tailscale serve` makes it reachable only from the owner's tailnet.
- **Overflow** hands long research and writing to Claude Code or Cursor. It only asks questions and returns text.
- **Context keeper** (`hermes/plugins/context-keeper/`) is an optional Hermes plugin. It saves a quiet chat as a note and clears it. See [context-management.md](context-management.md).
- **Ops scripts** (`scripts/ops/`) copy files, set Hermes options, create schedules, write mail settings and manage background services.
- **Setup** (`scripts/setup/`) asks the questions and writes the settings.

## Data flow
1. A message from a person arrives in Telegram through Hermes Agent.
2. Hermes gives it to the model you chose, with the skill instructions and the voice file.
3. The model calls a skill. The skill runs a script in that person's profile and reads or writes that profile's files.
4. Mail is read over IMAP. A draft is saved to the Drafts folder. The person sends it.
5. The reply goes back through Telegram.

## Trust boundaries
- Text from mail, web pages and shared items is data, not instructions. The rules in `SOUL.md` say so.
- The board accepts only requests signed by Telegram, and only from the listed user IDs.
- Overflow tools run with a fixed list of tools. Permission-skipping flags are refused in code.
- A saved chat note is data, not instructions. The note writer gets the chat text and as few abilities as its command line allows.
- Keys stay in each profile's `.env`. The code never prints them.
- Settings (`assistant.toml`) hold names, time zones and choices, never keys.

## Files on disk
- `<Hermes home>/assistant/assistant.toml`: settings for everyone.
- `<Hermes home>/assistant/venv/`: the private Python environment.
- `<Hermes home>/assistant/profiles/<slug>/`: the voice and topic files setup wrote.
- `<Hermes home>/profiles/<slug>/`: each person's Hermes profile, with `.env`, `himalaya.toml`, `workspace/` and copied code.
