# Context management

The context keeper is an optional Hermes plugin. It saves a quiet chat as a short note, clears it, and lets the person bring it back. It is off until you turn it on in setup.

## Why

A chat that is never cleared gets sent to the model again, in full, on every call. In one real install, a single conversation grew past 100,000 tokens per call. A reply that used one tool needed two calls, which broke a per-minute input limit on its own.

The free tier in that case allowed 10 requests a minute, 250,000 input tokens a minute and 1 million tokens a day. Your provider's limits will differ.

## Turn it on

```
python setup_assistant.py --section context
python setup_assistant.py --section finish
```

Then restart the Hermes gateway. The first command asks who writes the notes, which model to use, and how large a chat may get. It applies to everyone set up on this computer.

To turn it off, run the same two commands and answer no. Saved notes stay in `workspace/conversations/` until you delete them. The `compression`, `hooks` and `auxiliary` settings in Hermes also stay. Remove them with `hermes -p <profile> config unset <key>` if you want the Hermes defaults back.

## What the person sees

A silent status card appears under each reply:

```
🕔 I tuck this chat away in 5 minutes (at 4:35 PM)
No reply: I save a note of this chat and clear it.
🧠 ▰▰▱▱▱ 31% of 128K
[ ✅ Done ]  [ 🗜 Compress ]
```

- **Countdown.** The clock face shows the minutes left. "In 5 minutes" is drawn by Telegram itself from a `tg-time` tag, so it can stay current without the bot editing the message. An app that does not support the tag shows fixed text, in the person's own time zone.
- **Meter.** The input size of the last real model call, against the working budget.
- **Done.** Clears the chat and keeps nothing. This includes a saved topic that was brought back into the chat.
- **Compress.** Shown from 70% of the budget, if a note writer is set up. It writes a note, clears the chat and adds the note to the next message, so the same task carries on. If the note cannot be written, nothing changes.
- **After 5 quiet minutes.** The chat is parked: a note is saved, the chat is reset the way `/new` does it, and the card offers **Resume** and **Delete**.
- **Saved topics.** A new chat is told the titles of up to 10 saved topics. The model loads one with a tool when the person mentions it. Saved notes are marked as notes, not instructions.
- **Expiry.** After 30 days the bot asks **Keep** or **Delete**. Keep restarts the 30 days. An unanswered question clears the topic after one day.

Text commands: `/parked`, `/unpark <id>` and `/meter`. The model also has `conversation_resume` and `context_status`, so the person can ask how the buttons work.

Only the person listed in the profile's `TELEGRAM_ALLOWED_USERS` can press the buttons, in their own chat with the bot. A button on an old card does nothing.

## Who writes the note

You choose a writer, its model and an optional second writer.

| Writer | How it runs | What it can do |
|---|---|---|
| `none` | A plain extract of the last messages | Nothing leaves this computer. No Compress button |
| `claude` | Claude Code | No tools, no MCP servers, no saved session |
| `cursor` | Cursor agent in ask mode | Reads files. Ask mode is its only limit |
| `antigravity` | Google Antigravity (`agy`) in plan mode, with its sandbox | Its tools cannot be switched off from the command line |
| `command` | Any other AI tool you name | Depends on that tool. This project cannot check it |
| `model` | One call through Hermes, to the bot's own model or another model of the same provider | No tools |

The order is always: first writer, second writer, plain extract. The extract is saved to disk before the chat is reset, and a better note replaces it later. A failed writer never loses the saved extract. Very short chats keep the extract.

Command writers run in an empty temporary folder, from an argument list and never through a shell. They do not get the bot token or the mail passwords. Flags that skip permission checks are refused.

For `command`, write the program and its arguments. `{input_file}` becomes the path of the file to read and `{model}` becomes the model name. Without `{input_file}` the text is sent on standard input.

```toml
[context_keeper]
enabled = true
writer = "command"
writer_model = "some-model"
command = ["sometool", "--model", "{model}", "--prompt", "Follow the request in {input_file}"]
```

**Privacy and consent.** With any writer except `none`, chat text goes to that tool or provider without the person asking each time. It can include mail text. Setup says so and needs a yes for each writer. This is the one exception to "helpers are only called on request".

A note holds the goal, decisions, facts and pointers, the next step and the last exchange. A parked note is capped at about 1,500 tokens and a compressed note at about 4,000.

## The budget

The working budget is a choice, not the model's context window. It starts as the lower of 128,000 tokens and 75% of the model's context size, when setup knows that size. At 128,000 tokens a call, two calls use about a whole 250,000 per-minute allowance. Lower it if your limits are tight.

`apply_config.py` also sets a backstop for long tool loops inside one turn (`compression`), and raises the limit on plugin text (`hooks.output_spill.max_chars`), because Hermes cuts it at 10,000 characters by default and a 4,000 token note needs more.

A budget can also be keyed by part of a model name in a profile's `config.yaml`, under `context_keeper.budgets`.

## Keeping side calls off the main model

Hermes also calls a model to name each chat, to compress long turns and, after busy turns, to review the chat and update its skills. These use the main model unless you move them, and they count against its limits.

If the bot runs on OpenRouter, setup can move them. Give it one or more free models, best first. It is saved as `side_models`, and an empty list changes nothing.

The review needs a named provider. Hermes starts the review with no fallback list and ignores `fallback_chain` for it. With `extra_body.models`, [OpenRouter does the failover](https://openrouter.ai/docs/guides/routing/model-fallbacks) instead. The free-only check looks at all of these places.

## How it is built

| Part | File |
|---|---|
| Rules: meter, countdown text, note format, store, expiry | `scripts/runtime/lib/context_keeper.py` |
| Hermes plugin wiring: hooks, buttons, tools, commands | `hermes/plugins/context-keeper/__init__.py` |
| Behaviour: countdown, park, done, compress, resume | `hermes/plugins/context-keeper/keeper.py` |
| Note writers | `scripts/runtime/lib/note_writer.py`, run by `scripts/runtime/overflow.py compact` |
| Check against the installed Hermes, with a fake bot | `scripts/ops/check_context_keeper.py` |

Each profile has its own store in `workspace/conversations/`: an index, one Markdown note per topic, and a small state file that survives a restart. Profiles share nothing.

If the computer slept or the gateway restarted during a countdown, the chat is parked when the next message arrives.

The plugin uses some parts of Hermes that are not a public interface. After a Hermes update, run `scripts/ops/check_context_keeper.py` with Hermes's own Python. The file says how.

## Things learned about Hermes

- Plugin context over 10,000 characters is moved to a file, and the model sees only a short preview.
- The background review's model calls look like chat calls to a plugin. They are ignored after the reply, or they would overwrite the meter.
- `scripts/ops/sync.py` replaces each skill folder in a profile, so edits the review made there are lost. Copy the ones you want into the repository first, and read them before you share them.
- `hermes plugins enable` adds to the list of plugins. Setting `plugins.enabled` replaces the list.
- Some providers never bill credits for a model name ending `:free`, so it keeps the free limits even on a paid account.

## What was tested

- The unit tests cover the rules, the plugin with a fake gateway and bot, each writer's command line, the settings, the setup questions and the free-only check. They start no real AI tool.
- The Claude Code writer was run once by hand on Windows, on a made-up chat with a planted instruction. It wrote the note and did not follow the instruction.
- An earlier version of this plugin ran in a real chat with one person. The status card, **Done** and bringing a saved topic back were used there. The time zone handling, the choice of writers and the owner check are new since then.

Verified on deployment: `check_context_keeper.py`, the card and buttons on a phone, two profiles in one gateway, each writer on a real account, and OpenRouter switching models after a real failure.
