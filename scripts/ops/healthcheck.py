"""Start each person's board again if its port is closed. Run every 10 minutes.

Always exits 0, so a scheduler never shows a failure for a board that is simply off.
Writes one line per person with the state only. Never writes message text.
Usage: python scripts/ops/healthcheck.py [--dry-run]
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import board_service  # noqa: E402
import services  # noqa: E402


def port_open(port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def log(line: str) -> None:
    folder = C.assistant_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with (folder / "healthcheck.log").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{stamp} {line}\n")


def main(argv: list[str] | None = None, runner=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    for row in C.people():
        slug = row["slug"]
        try:
            port = C.board_port(slug)
            up = port_open(port)
            if up:
                state = "up"
            else:
                state = "down, start requested"
                plan = services.plan("start", board_service.service_for(slug))
                code = services.execute(plan, dry_run=args.dry_run, runner=runner)
                if code:
                    state = "down, start failed"
        except Exception as exc:  # never fail the scheduler; keep the message out of the log
            state = f"check error ({type(exc).__name__})"
        if args.dry_run:
            print(f"{slug}: {state}")
        else:
            log(f"board {slug}: {state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
