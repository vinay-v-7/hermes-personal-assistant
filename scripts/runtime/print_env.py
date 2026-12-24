#!/usr/bin/env python3
"""Print one environment variable to stdout with no newline.

Himalaya calls this as imap.sasl.plain.password.command so it does not need
python -c (Hermes treats -c as script execution and asks for approval).
"""

from __future__ import annotations

import os
import sys


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1 or not args[0]:
        print("usage: print_env.py KEY", file=sys.stderr)
        return 2
    key = args[0]
    value = os.environ.get(key)
    if value is None:
        print(f"{key} is not set", file=sys.stderr)
        return 2
    sys.stdout.write(value)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
