# Testing

## Automatic checks
```
python -m pytest
python scripts/public_scan.py . --history
```

The tests live in `tests/unit/`. They use temp folders and fake commands. They do not start Hermes, Tailscale, a browser or a bot, and they do not read a real `.env`.

Groups that are useful to run side by side on a slow computer:
```
python -m pytest tests/unit/test_[a-d]*.py
python -m pytest tests/unit/test_[e-n]*.py
python -m pytest tests/unit/test_[o-z]*.py
```

## What the automatic checks cover
- Settings, time zones (including the daylight saving gap and overlap), and elapsed time.
- Tasks, reminders, notes, lists, the digest and its sections, the brief, mail and calendar code, with fake services.
- The board: sign-in checks, the demo's refusal of other hosts, and the command line.
- The free-model guard, the deny list, the voice template, and the skill links.
- The ops scripts and service files, with fakes for Task Scheduler, launchd and systemd.
- The setup flow, from one person and from two, with scripted answers and fake commands. It also checks that a key never appears in output, settings or state.
- The context keeper, with a fake gateway, a fake bot and stand-in note writers.
- The public scan, with planted fake secrets and a clean folder.

## Manual checks on a real install
Run these on your own computer, after setup. Each one is marked as done when you have checked it.

| Check | Notes |
|---|---|
| One person: send a task, a reminder and a note from Telegram | Verified on deployment |
| Two people: each bot answers only its own person | Verified on deployment |
| Board opens on a phone through the tailnet, in light and dark | Verified on deployment |
| Demo at phone size (390 by 844) in light and dark | Verified on deployment |
| Mail draft appears in the Drafts folder, and nothing is sent | Verified on deployment |
| Calendar sign-in opens once per account and lists events | Verified on deployment |
| Digest arrives at the set time in the person's time zone | Verified on deployment |
| Restarting the computer brings the board back | Verified on deployment |
| A paid model is refused until the phrase is typed | Verified on deployment |
| Context keeper: `check_context_keeper.py` passes with Hermes's own Python | Verified on deployment |
| Context keeper: card, Done, Compress and Resume on a phone, and one note from the chosen writer | Verified on deployment |
| Uninstall removes the services and jobs and keeps the data | Verified on deployment |
