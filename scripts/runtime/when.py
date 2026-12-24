#!/usr/bin/env python3
"""Date and weekday answers in the person's own zone. JSON out. The model never counts days by hand.

  when.py now                          clock, this week, and the next 14 days with weekdays
  when.py resolve --text "next fri 5pm" exact candidates; ask the person when ambiguous
  when.py check --date 2026-11-06 --weekday fri   confirm a date falls on a weekday
"""

from __future__ import annotations

import argparse
import json
import sys

from lib.clock import WEEKDAYS_FULL, check_weekday, describe_day, now_payload, parse_day, resolve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dates and weekdays in the person's zone. JSON out.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("now")
    res = sub.add_parser("resolve")
    res.add_argument("--text", required=True)
    chk = sub.add_parser("check")
    chk.add_argument("--date", required=True)
    chk.add_argument("--weekday")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "now":
            payload = now_payload()
        elif args.cmd == "resolve":
            payload = resolve(args.text)
        else:
            day = parse_day(args.date)
            payload = {
                "date": day.isoformat(),
                "weekday": WEEKDAYS_FULL[day.weekday()],
                "described": describe_day(day),
            }
            if args.weekday:
                try:
                    check_weekday(day, args.weekday)
                    payload["match"] = True
                except ValueError as exc:
                    payload["match"] = False
                    payload["error"] = str(exc)
    except ValueError as exc:
        out = {"error": str(exc), "hint": "Use the upcoming table below, or ask the person for the exact date."}
        out.update({"today": now_payload()["described"], "upcoming": now_payload()["upcoming"]})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
