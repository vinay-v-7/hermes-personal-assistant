"""Command line for the setup flow. Run it through python setup_assistant.py."""

from __future__ import annotations

import argparse
import subprocess
import time
from typing import Any, Callable

from . import sections as S
from . import store
from .prompt import NoTerminal, Prompter

MANUAL = (
    "No one is at the terminal, so the hidden key prompts were not run.\n"
    "Set the keys yourself: open the profile's .env in a text editor and add the lines\n"
    "OPENROUTER_API_KEY=..., TELEGRAM_BOT_TOKEN=..., GMAIL_APP_PASSWORD=... (values from the provider).\n"
    "Then run python setup_assistant.py again."
)


def status_lines(state: dict[str, Any]) -> list[str]:
    lines = []
    for name in S.SECTION_ORDER:
        entry = state.get("done", {}).get(name)
        if entry:
            lines.append(f"{name:<10} {entry['status']} ({entry['at']})")
        else:
            lines.append(f"{name:<10} not yet")
    return lines


def main(
    argv: list[str] | None = None,
    prompter: Prompter | None = None,
    runner: Callable[..., Any] = subprocess.run,
    imap_check: Callable[[str, str], bool] | None = None,
) -> int:
    ap = argparse.ArgumentParser(description="Set up the Hermes personal assistant. Run again to continue.")
    ap.add_argument("--section", choices=S.SECTION_ORDER, help="repeat one section only")
    ap.add_argument("--dry-run", action="store_true", help="show what would change; write and run nothing")
    ap.add_argument("--status", action="store_true", help="list what is done and stop")
    ap.add_argument("--uninstall", action="store_true", help="remove the board services and schedules; keep data and keys")
    args = ap.parse_args(argv)

    state = store.load_state()
    if args.status:
        print("\n".join(status_lines(state)))
        return 0

    ctx = S.Ctx(
        prompter=prompter or Prompter(),
        runner=runner,
        dry_run=args.dry_run,
        imap_check=imap_check,
        state=state,
        settings=store.load_settings(),
    )
    if args.uninstall:
        return 0 if S.uninstall(ctx) else 1
    names = [args.section] if args.section else S.SECTION_ORDER
    try:
        for name in names:
            if args.section is None and state["done"].get(name, {}).get("status") == "done":
                ctx.say(f"{name}: already done. Use --section {name} to repeat it.")
                continue
            ctx.say(f"\n== {name}")
            finished = S.SECTIONS[name](ctx)
            if not args.dry_run:
                state["done"][name] = {"status": "done" if finished else "skipped", "at": time.strftime("%Y-%m-%d")}
                store.save_state(state)
            if not finished:
                ctx.say(f"{name} was not finished. Run it again with: python setup_assistant.py --section {name}")
                return 1
    except NoTerminal:
        ctx.say(MANUAL)
        return 2
    except KeyboardInterrupt:
        ctx.say("\nStopped. Run python setup_assistant.py again to continue from here.")
        return 130
    ctx.say("\nSetup finished for the sections above.")
    return 0
