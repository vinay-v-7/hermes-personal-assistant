"""Build SOUL.md from the template. The Rules part is fixed. Setup writes only the header and the Voice part."""

from __future__ import annotations

import re

MAX_VOICE_CHARS = 2000
MAX_BOT_NAME = 30
HEADING = re.compile(r"^\s*#{1,6}\s")
LEFTOVER = re.compile(r"\{[a-z_]+\}")
HEADER_KEYS = ("bot_name", "name", "address", "pronouns")


class SoulError(ValueError):
    pass


def clean_voice(text: str) -> str:
    """Drop Markdown headings, so voice text cannot start a new Rules section."""
    lines = [ln for ln in text.replace("\r\n", "\n").split("\n") if not HEADING.match(ln)]
    cleaned = "\n".join(lines).strip()
    if len(cleaned) > MAX_VOICE_CHARS:
        raise SoulError(f"voice is longer than {MAX_VOICE_CHARS} characters")
    return cleaned


def render(template: str, values: dict[str, str], voice: str) -> str:
    for key in HEADER_KEYS:
        value = str(values.get(key) or "").strip()
        if not value or "\n" in value:
            raise SoulError(f"{key} must be one line of text")
    if len(values["bot_name"].strip()) > MAX_BOT_NAME:
        raise SoulError(f"bot name is longer than {MAX_BOT_NAME} characters")
    out = template
    for key in HEADER_KEYS:
        out = out.replace("{%s}" % key, str(values[key]).strip())
    if LEFTOVER.search(out.replace("{voice}", "")):
        raise SoulError("template has a placeholder that was not filled")
    # Voice goes in last, so braces typed by the person are never read as placeholders.
    return out.replace("{voice}", clean_voice(voice))


def rules_section(text: str) -> str:
    start = text.index("## Rules")
    end = text.index("## Voice")
    return text[start:end]
