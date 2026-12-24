"""Shared board at hermes_home()/shared/board.json. Both profile servers touch only this file."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import settings
from .clock import now_local, parse_aware
from .mail import cap_text
from .profile import hermes_home
from .store import atomic_write_json, locked

TITLE_CAP = 200
BODY_CAP = 20_000
ITEM_CAP = 200
KINDS = ("task", "reminder", "note", "list", "block", "event")
def people() -> tuple[str, ...]:
    """The people in assistant.toml: one slug, or two."""
    return settings.slugs()


def assignees() -> tuple[str, ...]:
    slugs = people()
    return slugs + ("both",) if len(slugs) == 2 else slugs




class VersionConflict(ValueError):
    def __init__(self, item: dict[str, Any]):
        super().__init__("version conflict")
        self.item = item


def board_path() -> Path:
    folder = hermes_home() / "shared"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "board.json"


def board_lock() -> Path:
    return board_path().with_name("board.json.lock")


def _new_id() -> str:
    return f"s-{uuid.uuid4().hex[:8]}"


def _load() -> dict[str, Any]:
    path = board_path()
    if not path.is_file():
        return {"items": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"items": data}
    data.setdefault("items", [])
    return data


def _empty_per_person() -> dict[str, Any]:
    return {slug: {"applied_version": 0} for slug in people()}


def list_items(*, include_deleted: bool = False) -> list[dict[str, Any]]:
    rows = []
    for item in _load().get("items") or []:
        if not include_deleted and item.get("deleted_at"):
            continue
        rows.append(dict(item))
    return rows


def get_item(item_id: str, *, include_deleted: bool = True) -> dict[str, Any] | None:
    for item in _load().get("items") or []:
        if item.get("id") != item_id:
            continue
        if not include_deleted and item.get("deleted_at"):
            continue
        return dict(item)
    return None


def add_item(kind: str, fields: dict[str, Any], by: str) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    if by not in people():
        raise ValueError(f"by must be one of {', '.join(people())}")
    assignee = fields.get("assignee") or "both"
    if assignee not in assignees():
        raise ValueError(f"assignee must be one of {', '.join(assignees())}")
    now = now_local().isoformat(timespec="seconds")
    item: dict[str, Any] = {
        "id": _new_id(),
        "kind": kind,
        "title": cap_text(str(fields.get("title") or ""), TITLE_CAP) or kind.title(),
        "body": cap_text(str(fields.get("body") or ""), BODY_CAP),
        "items": _cap_items(fields.get("items") or []),
        "assignee": assignee,
        "due": fields.get("due"),
        "at": fields.get("at"),
        "start": fields.get("start"),
        "end": fields.get("end"),
        "date": fields.get("date"),
        "repeat": fields.get("repeat") or "none",
        "scope": fields.get("scope") or "personal",
        "done": False,
        "done_by": None,
        "done_at": None,
        "deleted_at": None,
        "created_by": by,
        "updated_by": by,
        "created_at": now,
        "updated_at": now,
        "version": 1,
        "per_person": _empty_per_person(),
    }
    with locked(board_lock()):
        data = _load()
        data.setdefault("items", []).append(item)
        atomic_write_json(board_path(), data)
    return dict(item)


def _cap_items(items: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        out.append(
            {
                "id": str(raw.get("id") or f"i-{uuid.uuid4().hex[:8]}"),
                "text": cap_text(str(raw.get("text") or ""), ITEM_CAP) or "Item",
                "checked": bool(raw.get("checked")),
            }
        )
    return out


def update_item(
    item_id: str,
    fields: dict[str, Any],
    by: str,
    version: int,
) -> dict[str, Any]:
    if by not in people():
        raise ValueError(f"by must be one of {', '.join(people())}")
    with locked(board_lock()):
        data = _load()
        for item in data.get("items") or []:
            if item.get("id") != item_id:
                continue
            if int(item.get("version") or 0) != int(version):
                raise VersionConflict(dict(item))
            for key in (
                "title",
                "body",
                "assignee",
                "due",
                "at",
                "start",
                "end",
                "date",
                "repeat",
                "scope",
                "items",
            ):
                if key not in fields:
                    continue
                value = fields[key]
                if key == "title":
                    item[key] = cap_text(str(value or ""), TITLE_CAP) or item.get("title")
                elif key == "body":
                    item[key] = cap_text(str(value or ""), BODY_CAP)
                elif key == "assignee":
                    if value not in assignees():
                        raise ValueError(f"assignee must be one of {', '.join(assignees())}")
                    item[key] = value
                elif key == "items":
                    item[key] = _cap_items(value or [])
                else:
                    item[key] = value
            item["version"] = int(item.get("version") or 0) + 1
            item["updated_by"] = by
            item["updated_at"] = now_local().isoformat(timespec="seconds")
            atomic_write_json(board_path(), data)
            return dict(item)
    raise KeyError(item_id)


def set_done(item_id: str, by: str, *, done: bool = True) -> dict[str, Any]:
    if by not in people():
        raise ValueError(f"by must be one of {', '.join(people())}")
    with locked(board_lock()):
        data = _load()
        for item in data.get("items") or []:
            if item.get("id") != item_id:
                continue
            item["done"] = bool(done)
            item["done_by"] = by if done else None
            item["done_at"] = now_local().isoformat(timespec="seconds") if done else None
            item["version"] = int(item.get("version") or 0) + 1
            item["updated_by"] = by
            item["updated_at"] = now_local().isoformat(timespec="seconds")
            atomic_write_json(board_path(), data)
            return dict(item)
    raise KeyError(item_id)


def soft_delete(item_id: str, by: str) -> dict[str, Any]:
    if by not in people():
        raise ValueError(f"by must be one of {', '.join(people())}")
    with locked(board_lock()):
        data = _load()
        for item in data.get("items") or []:
            if item.get("id") != item_id:
                continue
            item["deleted_at"] = now_local().isoformat(timespec="seconds")
            item["version"] = int(item.get("version") or 0) + 1
            item["updated_by"] = by
            item["updated_at"] = now_local().isoformat(timespec="seconds")
            atomic_write_json(board_path(), data)
            return dict(item)
    raise KeyError(item_id)


def set_per_person(item_id: str, profile: str, data_patch: dict[str, Any]) -> dict[str, Any]:
    """Update per_person[profile] without bumping version."""
    if profile not in people():
        raise ValueError(f"profile must be one of {', '.join(people())}")
    with locked(board_lock()):
        data = _load()
        for item in data.get("items") or []:
            if item.get("id") != item_id:
                continue
            per = dict(item.get("per_person") or _empty_per_person())
            row = dict(per.get(profile) or {})
            row.update(data_patch)
            per[profile] = row
            item["per_person"] = per
            atomic_write_json(board_path(), data)
            return dict(item)
    raise KeyError(item_id)


def purge(*, now: datetime | None = None, days: int = 7) -> list[str]:
    """Remove items deleted more than `days` ago whose applied_version is current for both."""
    now = now or now_local()
    cutoff = now - timedelta(days=days)
    removed: list[str] = []
    with locked(board_lock()):
        data = _load()
        kept: list[dict[str, Any]] = []
        for item in data.get("items") or []:
            deleted_at = item.get("deleted_at")
            if not deleted_at:
                kept.append(item)
                continue
            try:
                when = parse_aware(str(deleted_at))
            except ValueError:
                kept.append(item)
                continue
            if when > cutoff:
                kept.append(item)
                continue
            version = int(item.get("version") or 0)
            per = item.get("per_person") or {}
            applied = True
            for person in people():
                row = per.get(person) or {}
                if int(row.get("applied_version") or 0) < version:
                    applied = False
                    break
            if applied:
                removed.append(str(item.get("id")))
            else:
                kept.append(item)
        if removed:
            data["items"] = kept
            atomic_write_json(board_path(), data)
    return removed
