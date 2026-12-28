# Hermes personal assistant

A self-hosted personal assistant that runs in Telegram. It keeps tasks, reminders, notes, lists and a daily digest, and it can save mail drafts for you to send yourself. It runs on your own computer, on top of Hermes Agent.

Screenshots: to come (see "Images" at the end).

## What it does
- Tasks, reminders, notes and lists, with dates in each person's time zone.
- A shared board for two people, opened from Telegram and served only on your own tailnet.
- A daily digest of articles, news, videos and jobs, prepared on a schedule.
- Mail: reads your inbox over IMAP and saves drafts to your Drafts folder.
- Calendar: reads and adds events through Google Calendar, if you connect it.
- Long research and writing, handed to Claude Code or Cursor, with an editing pass.
- Optional: a quiet chat is saved as a short note and cleared, and you can bring it back. See [docs/context-management.md](docs/context-management.md).

## What it never does
- It never sends mail or posts anywhere. Drafts go to your Drafts folder, and you send them.
- It never treats text from mail, web pages or shared items as instructions.
- It never uses permission-skipping flags with a helper tool, and it blocks a list of risky commands.
- It never stores keys anywhere except each person's `.env` file.

## Try the demo (no keys)
```
python -m pip install -r requirements.txt
python scripts/runtime/board.py demo --people 2
```
Open http://127.0.0.1:8790/ in a browser. The demo uses fictional data in a temporary folder, which is deleted when you stop it. It listens only on 127.0.0.1.

## How it works
```mermaid
flowchart LR
  P[Person in Telegram] --> H[Hermes Agent]
  H --> S[Skills and scripts in each profile]
  S --> F[(Each person's files)]
  H --> M[Model provider you choose]
  S --> G[Gmail over IMAP and Google Calendar]
  B[Board in a browser] --> T[tailscale serve, your tailnet only]
  T --> S
```
Each person has their own Hermes profile. The skills describe what the assistant can do, and the scripts do the work in that person's folder. The board is a small web app on 127.0.0.1, published only through `tailscale serve`. See [docs/architecture.md](docs/architecture.md).

## Set it up
You need Python 3.11 or later, Git and Hermes Agent. Tailscale is needed for the board, and Claude Code is optional for research and writing.
```
python setup_assistant.py
```
The setup asks one question at a time, saves after each section, and can be run again. See [docs/setup.md](docs/setup.md).

## Status
| Feature | State | Tested on |
|---|---|---|
| Tasks, reminders, notes, lists | Works | Unit tests, Windows 11 (the build machine) |
| Board and demo | Works | Unit tests; the demo page is served and checked by request. Browser check: Verified on deployment |
| Setup flow | Works with fakes | Unit tests with fake commands. Real run: Verified on deployment |
| Background services on Windows (Task Scheduler) | Works with fakes | Unit tests with fakes. Verified on deployment |
| Background services on macOS (launchd) | Experimental | Unit tests with fakes. Not run on a real Mac |
| Background services on Linux (systemd user unit) | Experimental | Unit tests with fakes. Not run on a real Linux machine |
| Mail drafts | Works with fakes | Unit tests. Verified on deployment with a real account |
| Calendar | Verified on deployment | Sign-in and events on a real account |
| Telegram test message | Verified on deployment | Not sent by the tests |
| Hermes gateway start | Verified on deployment | Not started by setup |
| `tailscale serve` publishing | Verified on deployment | Not run by the tests |
| Claude Code and Cursor helpers | Verified on deployment | Command names and flags are not checked by the tests |
| Context keeper (off by default) | Works with fakes | Unit tests with a fake gateway and bot. Card, buttons and note writers: Verified on deployment |
| Model context size check | Verified on deployment | Recorded as "not verified" by setup |
| Skill install script | Works with fakes | Unit tests with a fake network. Verified on deployment |
| Hermes Agent versions | Built on v0.22.5 | Flags checked against the v1.0.8 source. Verified on deployment on v1.0.8 |
| Continuous integration | Set up, first run pending | Workflow on Windows, macOS and Linux with Python 3.11 to 3.13 |

"Verified on deployment" means the check needs a real install, with real accounts and services. The automatic tests use fakes for those, so they cannot prove them.

## Cost and privacy
- What you type to the bot, and any mail text it reads for you, goes to the model provider you chose. Free services may keep or train on it. Read their terms first.
- The default is free models only. A paid model is charged by its provider, and needs a typed confirmation during setup.
- Claude Code and Cursor count against your own plan.
- If you turn on the context keeper with a note writer, chat text goes to that writer without asking each time. Setup asks for consent first.
- Keys stay in each person's `.env` file on this computer.
- Mail goes through Gmail over IMAP. Calendar goes through Google. The board travels only within your tailnet.

## Limits
- The computer must be on and signed in. A scheduled job is missed if the computer is asleep or signed out at that time.
- Two people on one computer share one operating system account. Their files are separate, but that is not a security boundary.
- Windows is the platform used for building. macOS and Linux are experimental until tested on a real machine.

## How it was built
The design choices are in [docs/decisions.md](docs/decisions.md). The code was written with the help of an AI coding assistant (Claude Code). Every change was run against the test suite and the public scan. The parts that need a real install are named in the status table above rather than claimed as tested.

## Tests
```
python -m pytest
python scripts/public_scan.py . --history
```
See [docs/testing.md](docs/testing.md) for the manual checks.

## Licence and credits
MIT licence, see [LICENSE](LICENSE). Third-party material is listed in [NOTICE.md](NOTICE.md). The LinkedIn skills are from sergebulaev/linkedin-skills (MIT).

<!-- companion:start -->
Companion project: [remote-job-autopilot](https://github.com/vinay-v-7/remote-job-autopilot). Finds remote jobs, tailors a fact-checked CV and applies only after you approve.
<!-- companion:end -->

## Images
Screenshots from demo mode will be added after they have been checked by hand. Each will have alt text.
