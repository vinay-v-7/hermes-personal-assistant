#!/usr/bin/env python3
"""Visual board CLI: serve, url, setup-menu, reconcile, shared."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from lib import board_actions, board_reconcile, settings, shared_store
from lib.envfile import load_dotenv
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir
from lib.tgsend import telegram_set_menu_button

def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def ports_for(profile: str) -> tuple[int, int]:
    row = settings.person(profile)
    local = int(os.environ.get("BOARD_PORT") or row.get("board_port") or 8781)
    https = int(os.environ.get("BOARD_HTTPS_PORT") or row.get("board_https_port") or 8443)
    return local, https


def tailscale_dns() -> str:
    try:
        result = subprocess.run(
            ["tailscale", "status", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("tailscale is not installed") from exc
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "tailscale status failed").strip())
    data = json.loads(result.stdout or "{}")
    self_node = data.get("Self") or {}
    dns = self_node.get("DNSName") or ""
    dns = str(dns).rstrip(".")
    if not dns:
        raise RuntimeError("tailscale Self.DNSName is empty")
    return dns


def board_url(profile: str) -> str:
    _, https_port = ports_for(profile)
    return f"https://{tailscale_dns()}:{https_port}/"


def cmd_url(profile_dir: Path) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    try:
        url = board_url(profile)
    except RuntimeError as exc:
        die(str(exc))
    return {"profile": profile, "url": url}


def cmd_setup_menu(profile_dir: Path) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    env = load_dotenv(profile_dir / ".env")
    token = env.get("TELEGRAM_BOT_TOKEN")
    if not token:
        die("TELEGRAM_BOT_TOKEN missing")
    try:
        url = board_url(profile)
    except RuntimeError as exc:
        die(str(exc))
    result = telegram_set_menu_button(token, url, text="Board")
    return {"profile": profile, "url": url, "telegram": result}


def cmd_reconcile(profile_dir: Path) -> dict[str, Any]:
    return board_reconcile.reconcile(profile_dir)


def cmd_shared(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    if len(settings.slugs()) < 2:
        die("Handoff needs a second person. Run python setup_assistant.py --section people.")
    me = resolve_profile_name(profile_dir)
    if args.shared_cmd == "list":
        return {"profile": me, "items": shared_store.list_items()}
    if args.shared_cmd == "add":
        fields = {
            "title": args.title,
            "assignee": args.assignee,
            "due": args.due,
            "at": args.at,
            "body": args.body or "",
        }
        return board_actions.add_shared(profile_dir, args.kind, fields)
    if args.shared_cmd == "done":
        return board_actions.done_shared(profile_dir, args.id)
    if args.shared_cmd == "delete":
        return board_actions.delete_shared(profile_dir, args.id, confirm=True)
    die(f"unknown shared command: {args.shared_cmd}")


def _setup_logging(profile_dir: Path) -> None:
    log_dir = workspace_dir(profile_dir) / "board"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "board.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"),
        ],
    )

    def _hook(exc_type, exc, tb):
        logging.critical("uncaught", exc_info=(exc_type, exc, tb))

    sys.excepthook = _hook
    threading.excepthook = lambda a: logging.critical(
        "thread %s crashed", a.thread.name if a.thread else "?", exc_info=(a.exc_type, a.exc_value, a.exc_traceback)
    )


def cmd_serve(profile_dir: Path) -> int:
    from lib.board_server import create_server

    profile = resolve_profile_name(profile_dir)
    # Load optional overrides from this profile's .env into os.environ for ports_for.
    env = load_dotenv(profile_dir / ".env")
    for key in ("BOARD_PORT", "BOARD_HTTPS_PORT"):
        if env.get(key) and key not in os.environ:
            os.environ[key] = env[key]
    local_port, _https = ports_for(profile)
    _setup_logging(profile_dir)
    logging.info("starting board for %s on 127.0.0.1:%s", profile, local_port)

    stop = threading.Event()

    def reconcile_loop() -> None:
        while not stop.wait(20):
            try:
                board_reconcile.reconcile(profile_dir)
            except Exception:
                logging.exception("reconcile failed")

    def purge_loop() -> None:
        while not stop.wait(3600):
            try:
                shared_store.purge()
            except Exception:
                logging.exception("purge failed")

    threading.Thread(target=reconcile_loop, name="board-reconcile", daemon=True).start()
    threading.Thread(target=purge_loop, name="board-purge", daemon=True).start()
    try:
        board_reconcile.reconcile(profile_dir)
    except Exception:
        logging.exception("initial reconcile failed")

    server = create_server(profile_dir, "127.0.0.1", local_port)
    try:
        server.serve_forever()
        logging.info("serve_forever returned")
    except KeyboardInterrupt:
        stop.set()
        server.shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    raw = sys.argv[1:] if argv is None else list(argv)
    if raw[:1] == ["demo"]:
        # First, before any settings or profile lookup: the demo never reads the live Hermes folder.
        demo_parser = argparse.ArgumentParser(prog="board.py demo", description="fictional data on this computer only")
        demo_parser.add_argument("--people", type=int, choices=(1, 2), default=2)
        demo_parser.add_argument("--port", type=int, default=8790)
        demo_args = demo_parser.parse_args(raw[1:])
        from lib.board_demo import run_demo

        return run_demo(people=demo_args.people, port=demo_args.port)

    parser = argparse.ArgumentParser(description="Visual board.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    sub.add_parser("url")
    sub.add_parser("setup-menu")
    sub.add_parser("reconcile")
    sub.add_parser("demo", help="fictional data on this computer only (handled before this list is read)")

    shared = sub.add_parser("shared")
    shared_sub = shared.add_subparsers(dest="shared_cmd", required=True)
    shared_sub.add_parser("list")
    add = shared_sub.add_parser("add")
    add.add_argument("--kind", required=True, choices=shared_store.KINDS)
    add.add_argument("--title", required=True)
    add.add_argument("--assignee", default="both")  # checked after parsing, so no settings are read here
    add.add_argument("--due")
    add.add_argument("--at")
    add.add_argument("--body", default="")
    done = shared_sub.add_parser("done")
    done.add_argument("--id", required=True)
    delete = shared_sub.add_parser("delete")
    delete.add_argument("--id", required=True)

    args = parser.parse_args(raw)
    if args.cmd == "shared" and args.shared_cmd == "add" and args.assignee not in shared_store.assignees():
        die(f"assignee must be one of {', '.join(shared_store.assignees())}")
    profile_dir = resolve_profile_dir(Path(__file__))

    if args.cmd == "serve":
        return cmd_serve(profile_dir)

    if args.cmd == "url":
        payload = cmd_url(profile_dir)
    elif args.cmd == "setup-menu":
        payload = cmd_setup_menu(profile_dir)
    elif args.cmd == "reconcile":
        payload = cmd_reconcile(profile_dir)
    else:
        payload = cmd_shared(profile_dir, args)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
