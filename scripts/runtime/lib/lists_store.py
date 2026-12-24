"""Private checklists in workspace/lists.json."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .clock import now_local
from .mail import cap_text
from .profile import workspace_dir
from .store import atomic_write_json, locked

TITLE_CAP = 200
ITEM_CAP = 200


def _path(profile_dir: Path) -> Path:
    return workspace_dir(profile_dir) / "lists.json"


def _lock(profile_dir: Path) -> Path:
    return _path(profile_dir).with_name("lists.json.lock")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"lists": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"lists": data}
    data.setdefault("lists", [])
    return data


def list_lists(profile_dir: Path) -> list[dict[str, Any]]:
    return list(_load(_path(profile_dir)).get("lists") or [])


def get_list(profile_dir: Path, list_id: str) -> dict[str, Any] | None:
    for row in list_lists(profile_dir):
        if row.get("id") == list_id:
            return dict(row)
    return None


def add_list(profile_dir: Path, title: str, *, when: datetime | None = None) -> dict[str, Any]:
    when = when or now_local()
    row = {
        "id": _new_id("l"),
        "title": cap_text(title, TITLE_CAP) or "List",
        "items": [],
        "updated_at": when.isoformat(timespec="seconds"),
    }
    path = _path(profile_dir)
    with locked(_lock(profile_dir)):
        data = _load(path)
        data.setdefault("lists", []).append(row)
        atomic_write_json(path, data)
    return dict(row)


def update_list(
    profile_dir: Path,
    list_id: str,
    *,
    title: str | None = None,
    when: datetime | None = None,
) -> dict[str, Any] | None:
    when = when or now_local()
    path = _path(profile_dir)
    with locked(_lock(profile_dir)):
        data = _load(path)
        for row in data.get("lists") or []:
            if row.get("id") != list_id:
                continue
            if title is not None:
                row["title"] = cap_text(title, TITLE_CAP) or row.get("title")
            row["updated_at"] = when.isoformat(timespec="seconds")
            atomic_write_json(path, data)
            return dict(row)
    return None


def delete_list(profile_dir: Path, list_id: str) -> dict[str, Any] | None:
    path = _path(profile_dir)
    with locked(_lock(profile_dir)):
        data = _load(path)
        lists = list(data.get("lists") or [])
        for index, row in enumerate(lists):
            if row.get("id") != list_id:
                continue
            removed = lists.pop(index)
            data["lists"] = lists
            atomic_write_json(path, data)
            return dict(removed)
    return None


def add_item(
    profile_dir: Path,
    list_id: str,
    text: str,
    *,
    when: datetime | None = None,
) -> dict[str, Any] | None:
    when = when or now_local()
    item = {
        "id": _new_id("i"),
        "text": cap_text(text, ITEM_CAP) or "Item",
        "checked": False,
    }
    path = _path(profile_dir)
    with locked(_lock(profile_dir)):
        data = _load(path)
        for row in data.get("lists") or []:
            if row.get("id") != list_id:
                continue
            row.setdefault("items", []).append(item)
            row["updated_at"] = when.isoformat(timespec="seconds")
            atomic_write_json(path, data)
            return {"list": dict(row), "item": dict(item)}
    return None


def update_item(
    profile_dir: Path,
    list_id: str,
    item_id: str,
    *,
    text: str | None = None,
    checked: bool | None = None,
    when: datetime | None = None,
) -> dict[str, Any] | None:
    when = when or now_local()
    path = _path(profile_dir)
    with locked(_lock(profile_dir)):
        data = _load(path)
        for row in data.get("lists") or []:
            if row.get("id") != list_id:
                continue
            for item in row.get("items") or []:
                if item.get("id") != item_id:
                    continue
                if text is not None:
                    item["text"] = cap_text(text, ITEM_CAP) or item.get("text")
                if checked is not None:
                    item["checked"] = bool(checked)
                row["updated_at"] = when.isoformat(timespec="seconds")
                atomic_write_json(path, data)
                return {"list": dict(row), "item": dict(item)}
    return None


def delete_item(
    profile_dir: Path,
    list_id: str,
    item_id: str,
    *,
    when: datetime | None = None,
) -> dict[str, Any] | None:
    when = when or now_local()
    path = _path(profile_dir)
    with locked(_lock(profile_dir)):
        data = _load(path)
        for row in data.get("lists") or []:
            if row.get("id") != list_id:
                continue
            items = list(row.get("items") or [])
            for index, item in enumerate(items):
                if item.get("id") != item_id:
                    continue
                removed = items.pop(index)
                row["items"] = items
                row["updated_at"] = when.isoformat(timespec="seconds")
                atomic_write_json(path, data)
                return {"list": dict(row), "item": dict(removed)}
    return None


def set_checked(
    profile_dir: Path,
    list_id: str,
    item_id: str,
    checked: bool,
) -> dict[str, Any] | None:
    return update_item(profile_dir, list_id, item_id, checked=checked)
