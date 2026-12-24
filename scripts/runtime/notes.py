#!/usr/bin/env python3
"""Profile-local notes CLI. JSON out."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from lib import notes_store
from lib.profile import resolve_profile_dir, resolve_profile_name


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def cmd_list(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    rows = notes_store.list_notes(profile_dir, limit=args.limit)
    return {"profile": resolve_profile_name(profile_dir), "notes": rows}


def cmd_show(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    note = notes_store.get_note(profile_dir, args.id)
    if note is None:
        die(f"note not found: {args.id}")
    return {"profile": resolve_profile_name(profile_dir), "note": note}


def cmd_add(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    try:
        note = notes_store.add_note(profile_dir, args.title, args.body or "")
    except ValueError as exc:
        die(str(exc))
    return {"profile": resolve_profile_name(profile_dir), "note": note}


def cmd_update(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    try:
        note = notes_store.update_note(
            profile_dir,
            args.id,
            title=args.title,
            body=args.body,
        )
    except ValueError as exc:
        die(str(exc))
    if note is None:
        die(f"note not found: {args.id}")
    return {"profile": resolve_profile_name(profile_dir), "note": note}


def cmd_search(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    rows = notes_store.search_notes(profile_dir, args.text)
    return {"profile": resolve_profile_name(profile_dir), "notes": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile-local notes. JSON out.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    listing = sub.add_parser("list")
    listing.add_argument("--limit", type=int, default=30)

    show = sub.add_parser("show")
    show.add_argument("--id", required=True)

    add = sub.add_parser("add")
    add.add_argument("--title", required=True)
    add.add_argument("--body", default="")

    update = sub.add_parser("update")
    update.add_argument("--id", required=True)
    update.add_argument("--title")
    update.add_argument("--body")

    search = sub.add_parser("search")
    search.add_argument("--text", required=True)

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))

    if args.cmd == "list":
        payload = cmd_list(profile_dir, args)
    elif args.cmd == "show":
        payload = cmd_show(profile_dir, args)
    elif args.cmd == "add":
        payload = cmd_add(profile_dir, args)
    elif args.cmd == "update":
        payload = cmd_update(profile_dir, args)
    else:
        payload = cmd_search(profile_dir, args)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
