# Setup

This guide takes you from a fresh clone to a working assistant. The setup command asks one question at a time and saves after each section.

## Before you start
- Python 3.11 or later, and Git.
- Hermes Agent. Setup shows the install command if it is missing.
- Tailscale, on this computer and on each phone, if you want the board. Only `tailscale serve` is used. Funnel is never used.
- Claude Code, if you want research and writing help (optional).
- A Telegram account and one bot per person, made with @BotFather (set up in the Telegram section).
- A Gmail app password for each mailbox you want (optional).

## Run it
```
python setup_assistant.py
```

Useful options:
- `--status` lists what is done.
- `--section NAME` repeats one section. Names: check, people, voice, brain, telegram, mail, calendar, overflow, context, board, schedules, finish.
- `--dry-run` shows what would change. It writes nothing and runs no commands.
- `--uninstall` removes the board services and scheduled jobs. Your data, keys and settings stay.

If a section stops, run `python setup_assistant.py` again. Finished sections are skipped.

## The sections
| Section | What it asks | What it changes |
|---|---|---|
| check | Python, Git, Hermes Agent, its options, the private Python environment | Creates `assistant/venv` |
| people | One or two people, names, time zone, interests, digest sections | `assistant.toml` and a Hermes profile for each person |
| voice | Bot name, tone, humour, reply length, spelling, emoji, words to avoid | `SOUL.md` for each person, after three sample replies |
| brain | The model provider and model, with a privacy note; a paid choice needs a typed phrase | Each profile's `.env` key and Hermes model settings. Ends with a model check and a test question |
| telegram | Bot token (hidden) and numeric user ID for each person | Each profile's `.env` |
| mail | Zero, one or two Gmail accounts with app passwords (hidden) | Each profile's `.env` and `himalaya.toml` |
| calendar | Your own Google OAuth client file, then one browser sign-in per account | The token file in each profile's `google` folder |
| overflow | Research helper, editing pass, and models (tested with a short question) | `assistant.toml` only |
| context | Whether to save and clear quiet chats, who writes the notes (Claude Code, Cursor, Antigravity, another tool, a model, or none), the model, and a budget. Off by default | `assistant.toml` only. The finish section copies the plugin |
| board | Starts each board at sign-in and runs `tailscale serve` | Service files for your system |
| schedules | Shows the times, lets you change them, then creates the jobs | Hermes scheduled jobs |
| finish | Copies skills and settings into each profile and applies Hermes settings | Each profile's files |

## Keys and privacy
- A key is typed at a hidden prompt. It goes into that person's `.env` file, and nowhere else.
- Setup never prints a key. It shows "Key saved".
- With two people, you can use one key for both, or one each so you can revoke one alone.
- If no one is at the terminal, the key prompts do not run. Setup prints the steps to set keys by hand.

## Free models and paid models
- The default is free models only. A model ID must end with `:free`, or run on a local service on this computer.
- A paid model needs the phrase `I accept paid usage`. Without it, nothing is changed.

## Common problems
| Message | What to do |
|---|---|
| Python 3.11 or later is needed | Install a newer Python, open a new terminal, run setup again |
| Hermes Agent cannot be found | Run the install command shown, then open a new terminal |
| This Hermes version does not show the options the scheduled jobs need | Update Hermes Agent, or continue only if you accept that jobs may not be created |
| Claude Code is not signed in | Let setup open the browser sign-in, or run `claude auth login` yourself |
| The key was rejected | Copy the whole key again. Check the provider's key page |
| The model did not answer | Check your connection. Try a different model from the same provider |
| Could not sign in with that address and password | Use a Gmail app password, not your normal password. 2-Step Verification must be on |
| That file does not look like a Google OAuth client file | Download the Desktop app client JSON again from Google Cloud |
| It did not write a usable note | Sign in to that tool in a terminal, check the model name, then run the context section again |
| Tailscale is needed | Install Tailscale on this computer and your phone, and sign in on both |

## After setup
Start Hermes Agent for each profile as its docs describe. Setup does not start the gateway. Send `/start` to each bot yourself.

## Verified on deployment
These steps depend on the real services and computers. Setup tests use fake commands, so these are checked only on a real install:
- Telegram test message and the bot answering only the listed user.
- The Hermes gateway starting for each profile.
- `tailscale serve` publishing the board, and the board opening on a phone.
- Google Calendar sign-in.
- Claude Code and Cursor commands, their sign-in checks and model names.
- The context keeper: its card and buttons on a phone, and each note writer on a real account.
- Context size of each model, against the provider's catalogue.
- Scheduled jobs running at the set times.
