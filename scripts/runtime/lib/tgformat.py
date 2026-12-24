"""Telegram HTML helpers for script-sent messages."""

from __future__ import annotations

import html
import re

from .overflow_core import TELEGRAM_LIMIT

_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
NBSP = "\u00a0"


def esc(text: str) -> str:
    return html.escape(str(text or ""), quote=False)


def header(label: str) -> str:
    return f"<b><u>{esc(label)}</u></b>"


def item(title: str, details: list[str] | None = None) -> str:
    lines = [f"• {esc(title)}"]
    for detail in details or []:
        if detail is None or detail == "":
            continue
        lines.append(f"{NBSP * 3}◦ {esc(detail)}")
    return "\n".join(lines)


def strip_tags(text: str) -> str:
    return _TAG_RE.sub("", text or "")


def split_html(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split on line boundaries so HTML tags are never cut in half."""
    if not text:
        return [""]
    if len(text) <= limit:
        return [text]
    lines = text.split("\n")
    chunks: list[str] = []
    current = ""
    for line in lines:
        piece = line if not current else current + "\n" + line
        if len(piece) <= limit:
            current = piece
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(line) <= limit:
            current = line
            continue
        # Single overlong line: hard-split without breaking a mid-tag if possible.
        start = 0
        while start < len(line):
            end = min(start + limit, len(line))
            window = line[start:end]
            last_lt = window.rfind("<")
            last_gt = window.rfind(">")
            if last_lt > last_gt and end < len(line):
                end = start + last_lt
                if end <= start:
                    end = min(start + limit, len(line))
            chunks.append(line[start:end])
            start = end
        current = ""
    if current:
        chunks.append(current)
    return chunks or [""]
