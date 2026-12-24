"""Private notes under workspace/notes/*.md."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .clock import now_local, to_local
from .docdesk_core import slugify
from .mail import cap_text
from .profile import workspace_dir
from .store import locked

TITLE_CAP = 200
BODY_CAP = 20_000
FRONT_MATTER = re.compile(
    r"^---\s*\n(.*?)\n---\s*\n(.*)$",
    re.DOTALL,
)


def _notes_dir(profile_dir: Path) -> Path:
    path = workspace_dir(profile_dir) / "notes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _resolve_note_path(profile_dir: Path, note_id: str) -> Path:
    folder = _notes_dir(profile_dir).resolve()
    candidate = (folder / f"{note_id}.md").resolve()
    try:
        candidate.relative_to(folder)
    except ValueError as exc:
        raise ValueError("path outside notes/") from exc
    if ".." in Path(note_id).parts or "/" in note_id or "\\" in note_id:
        raise ValueError("path outside notes/")
    return candidate


def _parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    match = FRONT_MATTER.match(text)
    if not match:
        return {}, text
    meta: dict[str, Any] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "tags":
            inner = value.strip("[]")
            meta["tags"] = [t.strip().strip("'\"") for t in inner.split(",") if t.strip()]
        else:
            meta[key] = value
    return meta, match.group(2)


def _dump_note(title: str, created: str, body: str, tags: list[str] | None = None) -> str:
    lines = ["---", f"title: {title}", f"created: {created}"]
    if tags:
        tags_s = ", ".join(tags)
        lines.append(f"tags: [{tags_s}]")
    lines.append("---")
    lines.append("")
    lines.append(body.rstrip() + "\n")
    return "\n".join(lines)


def list_notes(profile_dir: Path, *, limit: int = 30) -> list[dict[str, Any]]:
    folder = _notes_dir(profile_dir)
    rows: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.md"), key=lambda p: p.name, reverse=True):
        note = get_note(profile_dir, path.stem)
        if note:
            rows.append(note)
        if len(rows) >= limit:
            break
    return rows


def get_note(profile_dir: Path, note_id: str) -> dict[str, Any] | None:
    path = _resolve_note_path(profile_dir, note_id)
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    meta, body = _parse_front_matter(text)
    return {
        "id": path.stem,
        "title": meta.get("title") or path.stem,
        "created": meta.get("created"),
        "tags": meta.get("tags") or [],
        "body": body,
        "path": str(path),
    }


def add_note(
    profile_dir: Path,
    title: str,
    body: str,
    *,
    when: datetime | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    when = to_local(when or now_local())
    title_c = cap_text(title, TITLE_CAP) or "Note"
    body_c = cap_text(body, BODY_CAP)
    slug = slugify(title_c)
    note_id = f"{when.strftime('%Y-%m-%d')}-{slug}"
    path = _resolve_note_path(profile_dir, note_id)
    # Avoid clobbering an existing note with the same slug.
    if path.is_file():
        note_id = f"{note_id}-{when.strftime('%H%M%S')}"
        path = _resolve_note_path(profile_dir, note_id)
    created = when.isoformat(timespec="seconds")
    lock = _notes_dir(profile_dir) / "notes.lock"
    with locked(lock):
        path.write_text(_dump_note(title_c, created, body_c, tags), encoding="utf-8")
    return get_note(profile_dir, note_id) or {
        "id": note_id,
        "title": title_c,
        "created": created,
        "tags": tags or [],
        "body": body_c,
        "path": str(path),
    }


def update_note(
    profile_dir: Path,
    note_id: str,
    *,
    title: str | None = None,
    body: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any] | None:
    path = _resolve_note_path(profile_dir, note_id)
    if not path.is_file():
        return None
    lock = _notes_dir(profile_dir) / "notes.lock"
    with locked(lock):
        current = get_note(profile_dir, note_id)
        if current is None:
            return None
        new_title = cap_text(title, TITLE_CAP) if title is not None else str(current["title"])
        new_body = cap_text(body, BODY_CAP) if body is not None else str(current["body"])
        new_tags = tags if tags is not None else list(current.get("tags") or [])
        created = str(current.get("created") or now_local().isoformat(timespec="seconds"))
        path.write_text(_dump_note(new_title or "Note", created, new_body, new_tags), encoding="utf-8")
    return get_note(profile_dir, note_id)


def delete_note(profile_dir: Path, note_id: str) -> dict[str, Any] | None:
    path = _resolve_note_path(profile_dir, note_id)
    if not path.is_file():
        return None
    lock = _notes_dir(profile_dir) / "notes.lock"
    with locked(lock):
        current = get_note(profile_dir, note_id)
        if current is None:
            return None
        path.unlink()
        return current


def search_notes(profile_dir: Path, text: str, *, limit: int = 30) -> list[dict[str, Any]]:
    needle = (text or "").strip().lower()
    if not needle:
        return []
    hits: list[dict[str, Any]] = []
    for note in list_notes(profile_dir, limit=200):
        blob = f"{note.get('title')}\n{note.get('body')}".lower()
        if needle in blob:
            hits.append(note)
        if len(hits) >= limit:
            break
    return hits
