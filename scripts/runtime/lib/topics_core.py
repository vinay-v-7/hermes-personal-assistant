"""Topic shortlist, formats, posting slots, and article rendering helpers."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import settings
from .clock import WEEKDAYS, describe, elapsed, now_local, to_local
from .jsonutil import parse_payload
from .store import atomic_write_json, locked
from .tgformat import esc, header, item

FORMATS = ("linkedin-post", "linkedin-article", "medium")
def medium_allowed(profile: str) -> bool:
    """Medium is a writing choice in the person's own settings."""
    return "medium" in (settings.person(profile).get("writing") or [])
FORMAT_KIND = {
    "linkedin-post": "post-draft",
    "linkedin-article": "article",
    "medium": "article",
}
FORMAT_ALIASES = {
    "post": "linkedin-post",
    "linkedin-post": "linkedin-post",
    "linkedin": "linkedin-post",
    "article": "linkedin-article",
    "linkedin-article": "linkedin-article",
    "blog": "linkedin-article",
    "medium": "medium",
}
PLATFORM_LABEL = {
    "linkedin-post": "LinkedIn",
    "linkedin-article": "LinkedIn",
    "medium": "Medium",
}
SLOT_KEY = {
    "linkedin-post": "linkedin",
    "linkedin-article": "linkedin",
    "medium": "medium",
}
SLOTS = {
    "linkedin": ("Wed", 16, 0),
    "medium": ("Thu", 18, 0),
}
SHORTLIST_SIZE = 5
WORDS_PER_MINUTE = 200
INLINE_LIMIT = 4000
POST_HARD_CAP = 3000


def allowed_formats(profile: str) -> tuple[str, ...]:
    if medium_allowed(profile):
        return FORMATS
    return tuple(f for f in FORMATS if f != "medium")


def normalize_format(value: str | None) -> str | None:
    if value is None:
        return None
    key = str(value).strip().lower().replace("_", "-").replace(" ", "-")
    return FORMAT_ALIASES.get(key)


def next_slot(fmt: str, now: datetime | None = None) -> datetime:
    now = to_local(now or now_local())
    key = SLOT_KEY.get(fmt) or ("medium" if fmt == "medium" else "linkedin")
    weekday_name, hour, minute = SLOTS[key]
    target_wd = WEEKDAYS.index(weekday_name)
    days_ahead = (target_wd - now.weekday()) % 7
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    candidate = candidate + timedelta(days=days_ahead)
    if days_ahead == 0 and candidate <= now:
        candidate = candidate + timedelta(days=7)
    if elapsed(candidate, now) < timedelta(hours=2):
        candidate = candidate + timedelta(days=7)
    return candidate


def slot_label(fmt: str, when: datetime | None = None) -> str:
    when = when or next_slot(fmt)
    key = SLOT_KEY.get(fmt, "linkedin")
    weekday_name, hour, minute = SLOTS[key]
    return f"{weekday_name} {hour:02d}:{minute:02d} {now_local().tzname()}"


class TopicStore:
    """Profile-local writing/topics.json: ideas, shortlist, history."""

    def __init__(self, path: Path):
        self.path = path

    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    def _empty(self) -> dict[str, Any]:
        return {"ideas": [], "shortlist": {}, "history": []}

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return self._empty()
        data = json_loads_obj(self.path)
        if not isinstance(data, dict):
            return self._empty()
        return {
            "ideas": list(data.get("ideas") or []),
            "shortlist": dict(data.get("shortlist") or {}),
            "history": list(data.get("history") or []),
        }

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path, data)

    def ideas(self) -> list[dict[str, Any]]:
        return list(self._load()["ideas"])

    def shortlist(self) -> dict[str, Any]:
        return dict(self._load()["shortlist"])

    def history(self) -> list[dict[str, Any]]:
        return list(self._load()["history"])

    def add_idea(self, text: str, when: datetime | None = None) -> dict[str, Any]:
        when = to_local(when or now_local())
        row = {
            "id": when.strftime("%Y%m%d%H%M%S"),
            "text": (text or "").strip(),
            "added": when.isoformat(timespec="seconds"),
        }
        with locked(self.lock_path()):
            data = self._load()
            data["ideas"].append(row)
            self._save(data)
        return row

    def list_ideas(self) -> list[dict[str, Any]]:
        return self.ideas()

    def drop_idea(self, index: int) -> dict[str, Any] | None:
        with locked(self.lock_path()):
            data = self._load()
            ideas = data["ideas"]
            if index < 1 or index > len(ideas):
                return None
            removed = ideas.pop(index - 1)
            self._save(data)
            return removed

    def set_shortlist(self, items: list[dict[str, Any]], when: datetime | None = None) -> dict[str, Any]:
        when = to_local(when or now_local())
        shortlist = {
            "created": when.isoformat(timespec="seconds"),
            "items": items,
        }
        with locked(self.lock_path()):
            data = self._load()
            data["shortlist"] = shortlist
            self._save(data)
        return shortlist

    def record_pick(
        self,
        *,
        title: str,
        fmt: str,
        angle: str = "",
        when: datetime | None = None,
    ) -> dict[str, Any]:
        when = to_local(when or now_local())
        row = {
            "title": title,
            "format": fmt,
            "angle": angle,
            "picked_at": when.isoformat(timespec="seconds"),
        }
        with locked(self.lock_path()):
            data = self._load()
            data["history"].append(row)
            data["history"] = data["history"][-50:]
            self._save(data)
        return row


def json_loads_obj(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_topics(text: str) -> dict[str, Any] | None:
    return parse_payload(text)


def validate_shortlist(payload: dict[str, Any] | None, profile: str) -> list[dict[str, Any]]:
    if not payload:
        return []
    rows = payload.get("topics") or payload.get("items") or []
    if not isinstance(rows, list):
        return []
    allowed = set(allowed_formats(profile))
    out: list[dict[str, Any]] = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        fmt = normalize_format(raw.get("format")) or "linkedin-post"
        if fmt not in allowed:
            fmt = "linkedin-article" if "linkedin-article" in allowed else "linkedin-post"
        sources = raw.get("sources") or []
        if not isinstance(sources, list):
            sources = []
        out.append(
            {
                "title": title,
                "angle": str(raw.get("angle") or "").strip(),
                "why_now": str(raw.get("why_now") or "").strip(),
                "format": fmt,
                "format_reason": str(raw.get("format_reason") or "").strip(),
                "sources": [str(s).strip() for s in sources if str(s).strip()],
            }
        )
        if len(out) >= SHORTLIST_SIZE:
            break
    return out


def render_shortlist_html(items: list[dict[str, Any]]) -> str:
    lines = [
        header("Weekly writing topics"),
        "",
        "Reply with a number to write it, or add a format: <code>2 as post</code> / "
        "<code>2 as article</code> / <code>2 as medium</code>.",
        "",
    ]
    for index, row in enumerate(items, start=1):
        fmt = row.get("format") or "linkedin-post"
        label = {
            "linkedin-post": "LinkedIn post",
            "linkedin-article": "LinkedIn article",
            "medium": "Medium",
        }.get(fmt, fmt)
        details = [
            f"Suggested: {label}",
            row.get("angle") or "",
            row.get("why_now") or "",
            row.get("format_reason") or "",
        ]
        lines.append(item(f"{index}. {row.get('title') or ''}", details))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def count_words(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text or ""))


def md_to_html(md: str) -> str:
    import markdown

    return markdown.markdown(
        md or "",
        extensions=["extra", "sane_lists", "smarty"],
        output_format="html5",
    )


def render_article_preview(md: str, *, max_chars: int = 1000) -> str:
    text = (md or "").strip()
    lines = text.splitlines()
    title = ""
    subtitle = ""
    h2s: list[str] = []
    body_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# ") and not title:
            title = stripped[2:].strip()
            continue
        if stripped.startswith("## "):
            h2s.append(stripped[3:].strip())
            continue
        if not subtitle and stripped and not stripped.startswith("#"):
            subtitle = stripped
        body_lines.append(line)
    first_para = ""
    blob = "\n".join(body_lines).strip()
    if blob:
        first_para = blob.split("\n\n")[0].strip()
        first_para = re.sub(r"^#+\s*", "", first_para)
    words = count_words(text)
    minutes = max(1, round(words / WORDS_PER_MINUTE))
    parts = [
        header(title or "Article draft"),
        "",
    ]
    if subtitle and subtitle != title:
        parts.append(esc(subtitle[:200]))
        parts.append("")
    parts.append(f"{words} words · ~{minutes} min read")
    if h2s:
        parts.append("")
        parts.append(header("Outline"))
        for heading in h2s[:8]:
            parts.append(f"• {esc(heading)}")
    if first_para:
        parts.append("")
        parts.append(header("Opening"))
        parts.append(esc(first_para[:400]))
    out = "\n".join(parts)
    if len(out) > max_chars:
        out = out[: max_chars - 1] + "…"
    return out


def split_inline_paragraphs(text: str, limit: int = INLINE_LIMIT) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    if not paras:
        return [""]
    chunks: list[str] = []
    current = ""
    for para in paras:
        piece = para if not current else current + "\n\n" + para
        if len(piece) <= limit:
            current = piece
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(para) <= limit:
            current = para
            continue
        start = 0
        while start < len(para):
            chunks.append(para[start : start + limit])
            start += limit
        current = ""
    if current:
        chunks.append(current)
    return chunks or [""]


def post_footer(text: str, fmt: str, when: datetime | None = None) -> str:
    n = len(text or "")
    when = when or next_slot(fmt)
    ok = "under 3,000" if n <= POST_HARD_CAP else "OVER 3,000 (flagged, not cut)"
    return (
        f"\n\n—\n{n} characters ({ok}). "
        f"Reminder set for {describe(when)}."
    )
