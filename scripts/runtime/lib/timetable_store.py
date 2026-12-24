"""Timetable JSON master under workspace/timetables/. Markdown is rendered from JSON."""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .clock import describe_day, now_local, parse_day, reject_past_day, to_local, week_bounds
from .mail import SCOPES, cap_text
from .profile import workspace_dir
from .store import atomic_write_json, locked

TITLE_CAP = 200
NOTES_CAP = 200
HHMM = re.compile(r"^\d{1,2}:\d{2}$")


def _new_id() -> str:
    return f"b-{uuid.uuid4().hex[:8]}"


def _timetables_dir(profile_dir: Path) -> Path:
    path = workspace_dir(profile_dir) / "timetables"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _parse_hhmm(value: str) -> tuple[int, int]:
    text = (value or "").strip()
    if not HHMM.fullmatch(text):
        raise ValueError(f"time must be HH:MM, got {value!r}")
    hour_s, minute_s = text.split(":")
    hour, minute = int(hour_s), int(minute_s)
    if hour > 23 or minute > 59:
        raise ValueError(f"not a valid time: {value!r}")
    return hour, minute


def _norm_hhmm(value: str) -> str:
    hour, minute = _parse_hhmm(value)
    return f"{hour:02d}:{minute:02d}"


def _json_path(folder: Path, week_start: date, kind: str) -> Path:
    return folder / f"{week_start.isoformat()}-{kind}.json"


def _md_path(json_path: Path) -> Path:
    return json_path.with_suffix(".md")


def render_md(doc: dict[str, Any]) -> str:
    kind = doc.get("kind") or "weekly"
    week_start = doc.get("week_start") or ""
    if kind == "weekly":
        header = f"# Week of {week_start}\n"
    else:
        header = f"# Day of {week_start}\n"
    lines = [
        header,
        "| Day | Start | End | Block | Notes |",
        "|-----|-------|-----|-------|-------|",
    ]
    blocks = sorted(
        list(doc.get("blocks") or []),
        key=lambda b: (str(b.get("date") or ""), str(b.get("start") or ""), str(b.get("title") or "")),
    )
    for block in blocks:
        try:
            day = parse_day(str(block.get("date") or ""))
            day_label = describe_day(day).rsplit(" ", 1)[0]  # "Wed 16 Dec"
        except ValueError:
            day_label = str(block.get("date") or "")
        lines.append(
            "| {day} | {start} | {end} | {title} | {notes} |".format(
                day=day_label,
                start=block.get("start") or "",
                end=block.get("end") or "",
                title=str(block.get("title") or "").replace("|", "/"),
                notes=str(block.get("notes") or "").replace("|", "/"),
            )
        )
    return "\n".join(lines) + "\n"


def _write_doc(path: Path, doc: dict[str, Any]) -> None:
    atomic_write_json(path, doc)
    _md_path(path).write_text(render_md(doc), encoding="utf-8")


def _load_doc(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}
    data.setdefault("blocks", [])
    return data


def _all_json_files(folder: Path) -> list[Path]:
    return sorted(folder.glob("*-weekly.json")) + sorted(folder.glob("*-daily.json"))


def _expand_block(block: dict[str, Any], start: date, end: date) -> list[dict[str, Any]]:
    try:
        base = parse_day(str(block.get("date") or ""))
    except ValueError:
        return []
    out: list[dict[str, Any]] = []
    if (block.get("repeat") or "none") == "weekly":
        cursor = base
        # Walk forward from base into the window, then fill same weekday.
        if cursor < start:
            delta = (start - cursor).days
            cursor = cursor + timedelta(days=delta)
            # Align to same weekday as base.
            while cursor.weekday() != base.weekday():
                cursor += timedelta(days=1)
        while cursor <= end:
            if cursor >= start:
                row = dict(block)
                row["date"] = cursor.isoformat()
                row["_source_date"] = base.isoformat()
                out.append(row)
            cursor += timedelta(days=7)
        return out
    if start <= base <= end:
        out.append(dict(block))
    return out


def blocks_in_range(profile_dir: Path, start: date, end: date) -> list[dict[str, Any]]:
    folder = _timetables_dir(profile_dir)
    rows: list[dict[str, Any]] = []
    for path in _all_json_files(folder):
        doc = _load_doc(path)
        for block in doc.get("blocks") or []:
            rows.extend(_expand_block(block, start, end))
    rows.sort(key=lambda b: (str(b.get("date") or ""), str(b.get("start") or "")))
    return rows


def _find_block(profile_dir: Path, block_id: str) -> tuple[Path, dict[str, Any], dict[str, Any]] | None:
    folder = _timetables_dir(profile_dir)
    for path in _all_json_files(folder):
        with locked(_lock_path(path)):
            doc = _load_doc(path)
            for block in doc.get("blocks") or []:
                if block.get("id") == block_id:
                    return path, doc, dict(block)
    return None


def add_block(
    profile_dir: Path,
    *,
    date_s: str,
    start: str,
    end: str,
    title: str,
    notes: str = "",
    scope: str = "personal",
    repeat: str = "none",
    calendar_event_id: str | None = None,
    kind: str = "weekly",
) -> dict[str, Any]:
    day = reject_past_day(parse_day(date_s))
    start_n = _norm_hhmm(start)
    end_n = _norm_hhmm(end)
    if start_n >= end_n:
        raise ValueError("start must be before end")
    if scope not in SCOPES:
        raise ValueError("scope must be personal or professional")
    if repeat not in {"none", "weekly"}:
        raise ValueError("repeat must be none or weekly")
    if kind not in {"weekly", "daily"}:
        raise ValueError("kind must be weekly or daily")
    monday, _ = week_bounds(day)
    week_start = day if kind == "daily" else monday
    folder = _timetables_dir(profile_dir)
    path = _json_path(folder, week_start, kind)
    block = {
        "id": _new_id(),
        "date": day.isoformat(),
        "start": start_n,
        "end": end_n,
        "title": cap_text(title, TITLE_CAP) or "Block",
        "notes": cap_text(notes, NOTES_CAP),
        "scope": scope,
        "repeat": repeat,
        "calendar_event_id": calendar_event_id,
    }
    with locked(_lock_path(path)):
        doc = _load_doc(path)
        if not doc:
            doc = {"kind": kind, "week_start": week_start.isoformat(), "blocks": []}
        doc.setdefault("blocks", []).append(block)
        _write_doc(path, doc)
    return dict(block)


def update_block(profile_dir: Path, block_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "date",
        "start",
        "end",
        "title",
        "notes",
        "scope",
        "repeat",
        "calendar_event_id",
    }
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"cannot update {sorted(unknown)}")
    found = _find_block(profile_dir, block_id)
    if found is None:
        return None
    path, _doc, _block = found
    with locked(_lock_path(path)):
        doc = _load_doc(path)
        for block in doc.get("blocks") or []:
            if block.get("id") != block_id:
                continue
            if "date" in fields and fields["date"] is not None:
                block["date"] = parse_day(str(fields["date"])).isoformat()
            if "start" in fields and fields["start"] is not None:
                block["start"] = _norm_hhmm(str(fields["start"]))
            if "end" in fields and fields["end"] is not None:
                block["end"] = _norm_hhmm(str(fields["end"]))
            if "title" in fields and fields["title"] is not None:
                block["title"] = cap_text(str(fields["title"]), TITLE_CAP) or block.get("title")
            if "notes" in fields and fields["notes"] is not None:
                block["notes"] = cap_text(str(fields["notes"]), NOTES_CAP)
            if "scope" in fields and fields["scope"] is not None:
                if fields["scope"] not in SCOPES:
                    raise ValueError("scope must be personal or professional")
                block["scope"] = fields["scope"]
            if "repeat" in fields and fields["repeat"] is not None:
                if fields["repeat"] not in {"none", "weekly"}:
                    raise ValueError("repeat must be none or weekly")
                block["repeat"] = fields["repeat"]
            if "calendar_event_id" in fields:
                block["calendar_event_id"] = fields["calendar_event_id"]
            start_n = block.get("start") or "00:00"
            end_n = block.get("end") or "00:00"
            if start_n >= end_n:
                raise ValueError("start must be before end")
            _write_doc(path, doc)
            return dict(block)
    return None


def delete_block(profile_dir: Path, block_id: str) -> dict[str, Any] | None:
    found = _find_block(profile_dir, block_id)
    if found is None:
        return None
    path, _doc, _block = found
    with locked(_lock_path(path)):
        doc = _load_doc(path)
        blocks = list(doc.get("blocks") or [])
        for index, block in enumerate(blocks):
            if block.get("id") != block_id:
                continue
            removed = blocks.pop(index)
            doc["blocks"] = blocks
            _write_doc(path, doc)
            return dict(removed)
    return None


def get_block(profile_dir: Path, block_id: str) -> dict[str, Any] | None:
    found = _find_block(profile_dir, block_id)
    if found is None:
        return None
    return found[2]


def import_md(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Parse a timetable markdown table. Unparsed rows are reported, never guessed."""
    text = path.read_text(encoding="utf-8")
    stem = path.stem
    kind = "daily" if stem.endswith("-daily") else "weekly"
    week_raw = stem[: -len(f"-{kind}")] if stem.endswith(f"-{kind}") else stem
    try:
        week_start = parse_day(week_raw)
    except ValueError:
        week_start = to_local(now_local()).date()
        monday, _ = week_bounds(week_start)
        week_start = monday if kind == "weekly" else week_start

    unparsed: list[str] = []
    blocks: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        if cells[0].lower() in {"day", "date"} or set(cells[0]) <= {"-", ":"}:
            continue
        day_cell, start_cell, end_cell, title_cell = cells[0], cells[1], cells[2], cells[3]
        notes_cell = cells[4] if len(cells) > 4 else ""
        try:
            start_n = _norm_hhmm(start_cell)
            end_n = _norm_hhmm(end_cell)
        except ValueError:
            unparsed.append(line)
            continue
        if start_n >= end_n:
            unparsed.append(line)
            continue
        day = _resolve_day_cell(day_cell, week_start, kind)
        if day is None:
            unparsed.append(line)
            continue
        blocks.append(
            {
                "id": _new_id(),
                "date": day.isoformat(),
                "start": start_n,
                "end": end_n,
                "title": cap_text(title_cell, TITLE_CAP) or "Block",
                "notes": cap_text(notes_cell, NOTES_CAP),
                "scope": "personal",
                "repeat": "none",
                "calendar_event_id": None,
            }
        )
    doc = {"kind": kind, "week_start": week_start.isoformat(), "blocks": blocks}
    return doc, unparsed


def _resolve_day_cell(cell: str, week_start: date, kind: str) -> date | None:
    text = (cell or "").strip()
    try:
        return parse_day(text)
    except ValueError:
        pass
    # "Wed 16 Dec" or "Wed" or "Monday"
    parts = text.replace(",", " ").split()
    if not parts:
        return None
    from .clock import weekday_index

    try:
        wd = weekday_index(parts[0])
    except ValueError:
        return None
    if kind == "daily":
        return week_start if week_start.weekday() == wd else None
    candidate = week_start + timedelta(days=(wd - week_start.weekday()) % 7)
    if len(parts) >= 2:
        # Prefer matching day-of-month if present.
        for token in parts[1:]:
            if token.isdigit():
                day_n = int(token)
                if candidate.day == day_n:
                    return candidate
                # Search this week only; do not guess outside.
                for offset in range(7):
                    d = week_start + timedelta(days=offset)
                    if d.day == day_n and d.weekday() == wd:
                        return d
                return None
    return candidate


def import_md_write(profile_dir: Path, path: Path) -> dict[str, Any]:
    doc, unparsed = import_md(path)
    folder = _timetables_dir(profile_dir)
    week_start = parse_day(str(doc["week_start"]))
    out = _json_path(folder, week_start, str(doc["kind"]))
    with locked(_lock_path(out)):
        _write_doc(out, doc)
    return {"path": str(out), "blocks": len(doc.get("blocks") or []), "unparsed": unparsed}
