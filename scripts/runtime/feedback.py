#!/usr/bin/env python3
"""Append a change request to this week's shared log."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.clock import iso_week_label, now_local
from lib.profile import display_name, hermes_home, resolve_profile_dir, resolve_profile_name
from lib.store import locked

TYPES = ("bug", "issue", "suggestion", "improvement")
ENTRY_RE = re.compile(r"^## CR-(\d{4}-W\d{2})-(\d+)\b", re.M)


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def feedback_dir() -> Path:
    """Feedback stays in the Hermes home, never in the repo, so nothing private is published."""
    return hermes_home() / "feedback"


def week_file(root: Path, when: datetime) -> Path:
    label = iso_week_label(when)
    folder = root
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"CR-{label}.md"


def next_seq(text: str, label: str) -> int:
    found = [int(match.group(2)) for match in ENTRY_RE.finditer(text) if match.group(1) == label]
    return (max(found) if found else 0) + 1


def header_for(when: datetime) -> str:
    label = iso_week_label(when)
    return f"# Change requests · {label}\n\nWeek of Monday start. One log for this assistant.\n"


def render_entry(
    *,
    seq: int,
    when: datetime,
    cr_type: str,
    title: str,
    area: str,
    reporter: str,
    words: str,
    expected: str = "",
    actual: str = "",
    story: str = "",
    criteria: list[str] | None = None,
    priority: str = "normal",
) -> str:
    label = iso_week_label(when)
    ident = f"CR-{label}-{seq:02d}"
    person = display_name(reporter)
    quoted = words.strip() or title
    expected = expected.strip() or "(not given)"
    actual = actual.strip() or "(not given)"
    story = story.strip() or f"As {person}, I want {title}, so that it works reliably."
    checks = criteria or [f"{title} behaves as expected"]
    criteria_md = "\n".join(f"  - [ ] {item}" for item in checks)
    return (
        f"## {ident} · {cr_type} · {area}\n"
        f"- Date: {when.strftime('%Y-%m-%d %H:%M')} {when.tzname()}\n"
        f"- Reported by: {reporter} ({person})\n"
        f"- Area: {area}\n"
        f"- Summary: {title}\n"
        f"- User's words: > {quoted}\n"
        f"- Expected: {expected}\n"
        f"- Actual: {actual}\n"
        f"- User story (draft): {story}\n"
        f"- Acceptance criteria (draft):\n"
        f"{criteria_md}\n"
        f"- Priority guess: {priority}\n"
        f"- Status: new\n"
    )


def add_entry(
    *,
    cr_type: str,
    title: str,
    area: str,
    words: str,
    reporter: str,
    when: datetime | None = None,
    root: Path | None = None,
    expected: str = "",
    actual: str = "",
    priority: str = "normal",
) -> dict[str, Any]:
    if cr_type not in TYPES:
        raise ValueError("type must be bug, issue, suggestion, or improvement")
    when = when or now_local()
    root = root or feedback_dir()
    path = week_file(root, when)
    lock = path.with_name(path.name + ".lock")
    label = iso_week_label(when)
    with locked(lock):
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        if not existing.strip():
            existing = header_for(when) + "\n"
        seq = next_seq(existing, label)
        ident = f"CR-{label}-{seq:02d}"
        entry = render_entry(
            seq=seq,
            when=when,
            cr_type=cr_type,
            title=title,
            area=area,
            reporter=reporter,
            words=words,
            expected=expected,
            actual=actual,
            priority=priority,
        )
        path.write_text(existing.rstrip() + "\n\n" + entry + "\n", encoding="utf-8")
    return {"id": ident, "file": str(path), "type": cr_type, "title": title}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append a change request.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("--type", required=True, choices=TYPES)
    add.add_argument("--title", required=True)
    add.add_argument("--area", required=True)
    add.add_argument("--text-file", required=True)
    add.add_argument("--expected", default="")
    add.add_argument("--actual", default="")
    add.add_argument("--priority", default="normal")
    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    reporter = resolve_profile_name(profile_dir)
    words = Path(args.text_file).read_text(encoding="utf-8")
    try:
        payload = add_entry(
            cr_type=args.type,
            title=args.title,
            area=args.area,
            words=words,
            reporter=reporter,
            expected=args.expected,
            actual=args.actual,
            priority=args.priority,
        )
    except (ValueError, FileNotFoundError) as exc:
        die(str(exc))
    payload["profile"] = reporter
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
