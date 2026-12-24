#!/usr/bin/env python3
"""Weekly topic shortlist, pick-to-research, ideas backlog, and inline re-send."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

from lib.clock import now_local
from lib.overflow_core import LANE_ASK, OverflowError, new_job
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir
from lib.topics_core import (
    FORMAT_KIND,
    medium_allowed,
    TopicStore,
    allowed_formats,
    normalize_format,
)
from overflow import spawn_worker

MEDIUM_REFUSED = "Medium is not set up yet for this profile."


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def writing_dir(profile_dir: Path) -> Path:
    path = workspace_dir(profile_dir) / "writing"
    path.mkdir(parents=True, exist_ok=True)
    return path


def topic_store(profile_dir: Path) -> TopicStore:
    return TopicStore(writing_dir(profile_dir) / "topics.json")


def topics_profile_path(profile_dir: Path) -> Path:
    return writing_dir(profile_dir) / "topics-profile.md"


def prompts_dir() -> Path:
    return Path(__file__).resolve().parent / "prompts"


def read_topics_template() -> str:
    path = prompts_dir() / "topics.md"
    if not path.is_file():
        die(f"missing topics prompt: {path}")
    return path.read_text(encoding="utf-8")


def recent_digest_titles(profile_dir: Path, days: int = 7) -> list[str]:
    path = workspace_dir(profile_dir) / "digest" / "history.jsonl"
    if not path.is_file():
        return []
    cutoff = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
    titles: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        day = str(row.get("date") or "")[:10]
        if day and day < cutoff:
            continue
        title = str(row.get("title") or "").strip()
        if title:
            titles.append(title)
    return titles[-40:]


def build_suggest_prompt(profile_dir: Path, profile: str) -> str:
    profile_text = ""
    path = topics_profile_path(profile_dir)
    if path.is_file():
        profile_text = path.read_text(encoding="utf-8").strip()
    store = topic_store(profile_dir)
    ideas = store.list_ideas()
    history = store.history()[-12:]
    digest_titles = recent_digest_titles(profile_dir)
    allowed = ", ".join(allowed_formats(profile))
    parts = [
        read_topics_template().rstrip(),
        "",
        f"Profile: {profile}",
        f"Allowed formats: {allowed}",
        "",
        "Audience and pillars:",
        profile_text or "(no topics-profile.md yet)",
        "",
        "Backlog ideas:",
    ]
    if ideas:
        for index, row in enumerate(ideas, start=1):
            parts.append(f"{index}. {row.get('text') or ''}")
    else:
        parts.append("(none)")
    parts.append("")
    parts.append("Recent history titles (avoid repeats):")
    if history:
        for row in history:
            parts.append(f"- {row.get('title') or ''} [{row.get('format') or ''}]")
    else:
        parts.append("(none)")
    parts.append("")
    parts.append("Recent digest article titles (last 7 days):")
    if digest_titles:
        for title in digest_titles:
            parts.append(f"- {title}")
    else:
        parts.append("(none)")
    parts.append("")
    parts.append("Return the JSON object now.")
    return "\n".join(parts)


def cmd_suggest(profile_dir: Path) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    prompt = build_suggest_prompt(profile_dir, profile)
    job = new_job(
        profile=profile,
        tool="claude",
        prompt=prompt,
        kind="topics",
        lane=LANE_ASK,
        deliver_mode="telegram",
    )
    spawn_worker()
    return {"profile": profile, "job": job["id"], "state": "queued", "kind": "topics"}


def resolve_pick_item(
    store: TopicStore,
    *,
    index: int | None,
    topic: str | None,
    fmt: str | None,
    profile: str,
) -> tuple[str, str, str]:
    angle = ""
    if topic:
        title = topic.strip()
        chosen = normalize_format(fmt) or "linkedin-post"
    else:
        shortlist = store.shortlist()
        items = list(shortlist.get("items") or [])
        if not index or index < 1 or index > len(items):
            die("pick needs a shortlist index, or --topic")
        row = items[index - 1]
        title = str(row.get("title") or "").strip()
        angle = str(row.get("angle") or "").strip()
        chosen = normalize_format(fmt) or normalize_format(row.get("format")) or "linkedin-post"
    if not title:
        die("topic title is empty")
    if chosen == "medium" and not medium_allowed(profile):
        die(MEDIUM_REFUSED)
    if chosen not in allowed_formats(profile):
        die(f"format not allowed for {profile}: {chosen}")
    return title, angle, chosen


def write_research_prompt(profile_dir: Path, title: str, angle: str) -> Path:
    folder = workspace_dir(profile_dir) / "overflow"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "topics-research-prompt.txt"
    body = (
        f"Research this writing topic thoroughly with cited sources.\n\n"
        f"Topic: {title}\n"
    )
    if angle:
        body += f"Angle: {angle}\n"
    body += (
        "\nProduce a research note the person can turn into a draft. "
        "Cite every claim. Put sources at the end as a list. Plain prose. No em dashes.\n"
    )
    path.write_text(body, encoding="utf-8")
    return path


def cmd_pick(
    profile_dir: Path,
    *,
    index: int | None = None,
    topic: str | None = None,
    fmt: str | None = None,
) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    store = topic_store(profile_dir)
    title, angle, chosen = resolve_pick_item(
        store, index=index, topic=topic, fmt=fmt, profile=profile
    )
    write_research_prompt(profile_dir, title, angle)
    prompt = Path(workspace_dir(profile_dir) / "overflow" / "topics-research-prompt.txt").read_text(
        encoding="utf-8"
    )
    kind = FORMAT_KIND[chosen]
    meta = {
        "then": {
            "kind": kind,
            "format": chosen,
            "topic": title,
            "angle": angle,
        }
    }
    job = new_job(
        profile=profile,
        tool="claude",
        prompt=prompt,
        kind="research",
        lane=LANE_ASK,
        meta=meta,
    )
    store.record_pick(title=title, fmt=chosen, angle=angle)
    spawn_worker()
    return {
        "profile": profile,
        "job": job["id"],
        "state": "queued",
        "topic": title,
        "format": chosen,
        "kind": "research",
        "then": meta["then"],
    }


def cmd_idea_add(profile_dir: Path, text: str) -> dict[str, Any]:
    row = topic_store(profile_dir).add_idea(text)
    return {"ok": True, "idea": row}


def cmd_idea_list(profile_dir: Path) -> dict[str, Any]:
    ideas = topic_store(profile_dir).list_ideas()
    return {"ideas": ideas, "count": len(ideas)}


def cmd_idea_drop(profile_dir: Path, index: int) -> dict[str, Any]:
    removed = topic_store(profile_dir).drop_idea(index)
    if not removed:
        die(f"no idea at index {index}")
    return {"ok": True, "dropped": removed}


def cmd_inline(profile_dir: Path, job_id: str) -> dict[str, Any]:
    """Back-compat: show the docdesk doc linked to this overflow job."""
    import docdesk
    from lib.docdesk_core import find_docs_for_job

    matches = find_docs_for_job(profile_dir, job_id)
    if not matches:
        die(f"no document found for job {job_id}")
    doc_id = str(matches[-1]["id"])
    shown = docdesk.cmd_show(profile_dir, doc_id=doc_id)
    shown["job"] = job_id
    return shown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Writing topic shortlist and pick.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("suggest")

    pick = sub.add_parser("pick")
    pick.add_argument("index", nargs="?", type=int)
    pick.add_argument("--topic")
    pick.add_argument("--format", dest="fmt")

    idea = sub.add_parser("idea")
    idea_sub = idea.add_subparsers(dest="idea_cmd", required=True)
    idea_add = idea_sub.add_parser("add")
    idea_add.add_argument("text")
    idea_sub.add_parser("list")
    idea_drop = idea_sub.add_parser("drop")
    idea_drop.add_argument("index", type=int)

    inline = sub.add_parser("inline")
    inline.add_argument("--job", required=True)

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    try:
        if args.cmd == "suggest":
            payload = cmd_suggest(profile_dir)
        elif args.cmd == "pick":
            if not args.topic and args.index is None:
                die("pick needs an index or --topic")
            payload = cmd_pick(
                profile_dir,
                index=args.index,
                topic=args.topic,
                fmt=args.fmt,
            )
        elif args.cmd == "idea":
            if args.idea_cmd == "add":
                payload = cmd_idea_add(profile_dir, args.text)
            elif args.idea_cmd == "list":
                payload = cmd_idea_list(profile_dir)
            else:
                payload = cmd_idea_drop(profile_dir, args.index)
        else:
            payload = cmd_inline(profile_dir, args.job)
    except OverflowError as exc:
        die(str(exc))
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        pass
