# Notes for AI coding tools

## Commands
- Install: `python -m pip install -r requirements.txt -r requirements-dev.txt`
- Test: `python -m pytest` (test folder: `tests/unit`)
- Scan before a commit: `python scripts/public_scan.py . --history`
- Demo: `python scripts/runtime/board.py demo --people 2`
- Setup: `python setup_assistant.py` (use `--dry-run` first, or `--section NAME`)

## Layout
- `scripts/runtime/`: the assistant code that runs inside each Hermes profile (copied by `scripts/ops/sync.py`).
- `scripts/runtime/lib/`: shared modules, including `settings.py` (reads `assistant.toml`) and `clock.py` (time zones).
- `scripts/ops/`: admin scripts (sync, config, schedules, mail repair, services, board service, healthcheck, calendar login).
- `scripts/setup/`: the setup flow, one module per concern, sections in `sections.py`.
- `hermes/`: skills, plugins, the SOUL template, the deny list (`deny-globs.txt`) and the himalaya example.
- `tests/unit/`: all tests. They use temp folders and fake commands.

## Hard rules
- Never open a `.env` file, anything under the Hermes folder (`%LOCALAPPDATA%\hermes` or `~/.hermes`), or a person's `data/` folder.
- Never print, log or save a key, token or password. Show a file and line instead.
- Never run `hermes`, `tailscale serve`, or a real bot while developing. Use fakes in tests.
- Never weaken a check: no skipped tests, no deleted assertions, no scan exceptions to get a pass.
- Build commands as argument lists. Never use `shell=True` or a shell string.
- Keep line endings LF. Keep docs plain: short sentences, no em dashes, sentence-case headings.
- Use `example.com` addresses and made-up names in tests and docs.
