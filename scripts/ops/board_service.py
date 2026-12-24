"""Run each person's board at sign-in, and publish it with tailscale serve.

Only `tailscale serve` is used, never `tailscale funnel`, so the board stays on the
owner's tailnet. The Telegram menu button is not set here: that needs the bot token,
so setup handles it.
Usage: python scripts/ops/board_service.py install|start|stop|status|remove [--dry-run]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import services  # noqa: E402


def label(slug: str) -> str:
    return f"hermes-assistant-board-{slug}"


def service_for(slug: str) -> services.Service:
    workdir = C.profile_dir(slug)
    board = workdir / "scripts" / "board.py"
    return services.Service(
        label=label(slug),
        argv=[str(C.venv_python()), str(board), "serve"],
        workdir=workdir,
        description=f"Hermes assistant board for {slug}",
    )


def serve_argv(slug: str) -> list[str]:
    argv = ["tailscale", "serve", f"--https={C.board_https_port(slug)}", f"http://127.0.0.1:{C.board_port(slug)}"]
    assert "funnel" not in argv
    return argv


def main(argv: list[str] | None = None, runner=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=services.ACTIONS)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    status = 0
    for row in C.people():
        slug = row["slug"]
        if not C.check_home_exists(slug):
            status = 1
            continue
        if args.action == "install" and not args.dry_run and not C.venv_python().exists():
            print("The venv is missing. Run python setup_assistant.py first.")
            return 1
        plan = services.plan(args.action, service_for(slug))
        code = services.execute(plan, dry_run=args.dry_run, runner=runner)
        if args.action in ("install", "start"):
            code = C.run(serve_argv(slug), dry_run=args.dry_run, runner=runner, may_fail=True) or code
        if code:
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
