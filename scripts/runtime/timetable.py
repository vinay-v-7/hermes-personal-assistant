#!/usr/bin/env python3
"""Profile-local timetable CLI. JSON out. Markdown is rendered from JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from lib.clock import parse_day
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir
from lib import timetable_store


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def cmd_list(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    try:
        start = parse_day(args.from_)
        end = parse_day(args.to)
    except ValueError as exc:
        die(str(exc))
    if end < start:
        die("--to must be on or after --from")
    blocks = timetable_store.blocks_in_range(profile_dir, start, end)
    return {
        "profile": resolve_profile_name(profile_dir),
        "from": start.isoformat(),
        "to": end.isoformat(),
        "blocks": blocks,
    }


def cmd_add(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    try:
        block = timetable_store.add_block(
            profile_dir,
            date_s=args.date,
            start=args.start,
            end=args.end,
            title=args.title,
            notes=args.notes or "",
            scope=args.scope,
            repeat=args.repeat,
            kind=args.kind,
        )
    except ValueError as exc:
        die(str(exc))
    return {"profile": resolve_profile_name(profile_dir), "block": block}


def cmd_update(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key in ("date", "start", "end", "title", "notes", "scope", "repeat"):
        value = getattr(args, key, None)
        if value is not None:
            fields[key] = value
    if not fields:
        die("update needs at least one field")
    try:
        block = timetable_store.update_block(profile_dir, args.id, **fields)
    except ValueError as exc:
        die(str(exc))
    if block is None:
        die(f"block not found: {args.id}")
    return {"profile": resolve_profile_name(profile_dir), "block": block}


def cmd_delete(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    block = timetable_store.delete_block(profile_dir, args.id)
    if block is None:
        die(f"block not found: {args.id}")
    return {"profile": resolve_profile_name(profile_dir), "block": block, "deleted": True}


def cmd_import_md(profile_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    folder = workspace_dir(profile_dir) / "timetables"
    if args.all:
        paths = sorted(folder.glob("*-weekly.md")) + sorted(folder.glob("*-daily.md"))
    elif args.path:
        paths = [Path(args.path)]
    else:
        die("import-md needs --all or --path")
    results = []
    for path in paths:
        if not path.is_file():
            results.append({"path": str(path), "error": "missing"})
            continue
        try:
            results.append(timetable_store.import_md_write(profile_dir, path))
        except Exception as exc:  # noqa: BLE001 — report per file
            results.append({"path": str(path), "error": str(exc)})
    return {"profile": resolve_profile_name(profile_dir), "imports": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile-local timetables. JSON out.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    listing = sub.add_parser("list")
    listing.add_argument("--from", dest="from_", required=True)
    listing.add_argument("--to", required=True)

    add = sub.add_parser("add")
    add.add_argument("--date", required=True)
    add.add_argument("--start", required=True)
    add.add_argument("--end", required=True)
    add.add_argument("--title", required=True)
    add.add_argument("--notes", default="")
    add.add_argument("--scope", default="personal", choices=("personal", "professional"))
    add.add_argument("--repeat", default="none", choices=("none", "weekly"))
    add.add_argument("--kind", default="weekly", choices=("weekly", "daily"))

    update = sub.add_parser("update")
    update.add_argument("--id", required=True)
    update.add_argument("--date")
    update.add_argument("--start")
    update.add_argument("--end")
    update.add_argument("--title")
    update.add_argument("--notes")
    update.add_argument("--scope", choices=("personal", "professional"))
    update.add_argument("--repeat", choices=("none", "weekly"))

    delete = sub.add_parser("delete")
    delete.add_argument("--id", required=True)

    import_md = sub.add_parser("import-md")
    import_md.add_argument("--all", action="store_true")
    import_md.add_argument("--path")

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))

    if args.cmd == "list":
        payload = cmd_list(profile_dir, args)
    elif args.cmd == "add":
        payload = cmd_add(profile_dir, args)
    elif args.cmd == "update":
        payload = cmd_update(profile_dir, args)
    elif args.cmd == "delete":
        payload = cmd_delete(profile_dir, args)
    else:
        payload = cmd_import_md(profile_dir, args)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
