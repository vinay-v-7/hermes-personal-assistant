"""Read and check assistant.toml. The file lives in the Hermes home, never in the repo."""
from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .profile import hermes_home

SLUGS = ("person1", "person2")
# Model names are passed as argv items, never through a shell. Never starts with "-".
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,99}$")
SECTIONS = ("articles", "news", "videos", "instagram", "jobs", "fellowships", "events")
_cache: tuple[Any, dict[str, Any]] | None = None


class SettingsError(ValueError):
    pass


def settings_path() -> Path:
    override = os.environ.get("ASSISTANT_SETTINGS")  # tests and demo only
    return Path(override) if override else hermes_home() / "assistant" / "assistant.toml"


def _fail(field: str, why: str) -> None:
    raise SettingsError(f"assistant.toml: {field} {why}. Run python setup_assistant.py")


def check(data: dict[str, Any]) -> dict[str, Any]:
    people = data.get("people") or []
    if not 1 <= len(people) <= 2:
        _fail("people", "must have one or two entries")
    for index, row in enumerate(people):
        where = f"people[{index}]"
        if row.get("slug") != SLUGS[index]:
            _fail(f"{where}.slug", f"must be {SLUGS[index]}")
        for key in ("name", "address", "bot_name", "timezone"):
            if not str(row.get(key) or "").strip():
                _fail(f"{where}.{key}", "is missing")
        try:
            ZoneInfo(row["timezone"])
        except Exception:
            _fail(f"{where}.timezone", "is not a known time zone name")
        bad = set(row.get("digest_sections") or []) - set(SECTIONS)
        if bad:
            _fail(f"{where}.digest_sections", f"has unknown values {sorted(bad)}")
    if (data.get("brain") or {}).get("policy", "free_only") not in ("free_only", "allow_paid"):
        _fail("brain.policy", "must be free_only or allow_paid")
    over = data.get("overflow") or {}
    if over.get("helper", "none") not in ("claude", "none"):
        _fail("overflow.helper", "must be claude or none")
    if over.get("polish", "none") not in ("claude", "cursor", "none"):
        _fail("overflow.polish", "must be claude, cursor or none")
    for key in ("collect_model", "write_model", "polish_model"):
        value = str(over.get(key) or "")
        if value and not MODEL_RE.match(value):
            _fail(f"overflow.{key}", "is not a valid model name")
    providers = (data.get("brain") or {}).get("providers", ["openrouter"])
    if not isinstance(providers, list) or not all(isinstance(p, str) and p.strip() for p in providers):
        _fail("brain.providers", "must be a list of provider names")
    return data


def load() -> dict[str, Any]:
    global _cache
    path = settings_path()
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        _fail("file", "was not found")
    if _cache and _cache[0] == key:
        return _cache[1]
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        _fail("file", f"is not valid TOML ({exc})")
    _cache = (key, check(data))
    return _cache[1]


def slugs() -> tuple[str, ...]:
    return tuple(p["slug"] for p in load()["people"])


def person(slug: str) -> dict[str, Any]:
    for row in load()["people"]:
        if row["slug"] == slug:
            return row
    raise SettingsError(f"assistant.toml: no person {slug}. Run python setup_assistant.py")


def display_name(slug: str) -> str:
    return next((p["name"] for p in load()["people"] if p["slug"] == slug), slug)


def other(slug: str) -> str | None:
    return next((s for s in slugs() if s != slug), None)


def timezone_for(slug: str) -> ZoneInfo:
    return ZoneInfo(person(slug)["timezone"])


def feature(name: str) -> bool:
    return bool((load().get("features") or {}).get(name, False))


def overflow_setting(key: str, default: str = "none") -> str:
    return str((load().get("overflow") or {}).get(key, default))


def brain_policy() -> str:
    return str((load().get("brain") or {}).get("policy", "free_only"))


def brain_providers() -> tuple[str, ...]:
    return tuple((load().get("brain") or {}).get("providers", ["openrouter"]))
