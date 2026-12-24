"""Connect the Google Calendar for one mailbox of one person. Opens a browser once per account.

Usage: python scripts/ops/calendar_auth.py SLUG personal|professional
Runs with the venv Python, which has the Google libraries. Prints no addresses or tokens.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
from lib import gcal  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("slug", choices=("person1", "person2"))
    ap.add_argument("mailbox", choices=("personal", "professional"))
    args = ap.parse_args(argv)
    try:
        result = gcal.run_auth(C.profile_dir(args.slug), args.mailbox)
    except gcal.CalendarError as exc:
        print(f"Calendar not connected: {exc}")
        return 1
    except Exception as exc:  # keep raw provider text out of the output
        print(f"Calendar not connected ({type(exc).__name__}). Try again.")
        return 1
    print(f"Calendar connected for the {args.mailbox} account of {args.slug}.")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
