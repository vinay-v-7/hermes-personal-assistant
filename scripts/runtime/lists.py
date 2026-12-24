#!/usr/bin/env python3
"""Profile-local lists CLI. JSON out."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from lib import lists_store
from lib.profile import resolve_profile_dir, resolve_profile_name


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def cmd_list(profile_dir: Path, _args: argparse.Namespace) -> dict[str, Any]:
    return {
        "profile": resolve_profile_name(profile_dir),
        "lists": lists_store.list_lists(profile_dir),
    }


def cmd_add_list(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    row = lists_store.add_list(profile_dir, args.title)
    return {"profile": resolve_profile_name(profile_dir), "list": row}


def cmd_add_item(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    result = lists_store.add_item(profile_dir, args.list_id, args.text)
    if result is None:
        die(f"list not found: {args.list_id}")
    return {"profile": resolve_profile_name(profile_dir), **result}


def cmd_check(profile_dir: Path, args: argparse.Namespace, checked: bool) -> dict[str, Any]:
    result = lists_store.set_checked(profile_dir, args.list_id, args.item_id, checked)
    if result is None:
        die(f"item not found: {args.item_id}")
    return {"profile": resolve_profile_name(profile_dir), **result}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile-local lists. JSON out.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")

    add_list = sub.add_parser("add-list")
    add_list.add_argument("--title", required=True)

    add_item = sub.add_parser("add-item")
    add_item.add_argument("--list-id", required=True)
    add_item.add_argument("--text", required=True)

    check = sub.add_parser("check")
    check.add_argument("--list-id", required=True)
    check.add_argument("--item-id", required=True)

    uncheck = sub.add_parser("uncheck")
    uncheck.add_argument("--list-id", required=True)
    uncheck.add_argument("--item-id", required=True)

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))

    if args.cmd == "list":
        payload = cmd_list(profile_dir, args)
    elif args.cmd == "add-list":
        payload = cmd_add_list(profile_dir, args)
    elif args.cmd == "add-item":
        payload = cmd_add_item(profile_dir, args)
    elif args.cmd == "check":
        payload = cmd_check(profile_dir, args, True)
    else:
        payload = cmd_check(profile_dir, args, False)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
