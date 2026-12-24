"""Resolve the Hermes profile from a script's own path.

The model never passes a profile name. Live layout after sync-hermes.ps1:

    %LOCALAPPDATA%\\hermes\\profiles\\<name>\\scripts\\mailtool.py
"""

from __future__ import annotations

import os
from pathlib import Path


class ProfileError(ValueError):
    pass


# Folder slugs stay person1 / person2; this map is for people-facing labels only.
def display_name(profile: str) -> str:
    from . import settings  # imported here to avoid a circular import

    return settings.display_name(profile)


def hermes_home() -> Path:
    override = os.environ.get("HERMES_HOME")
    if override:
        path = Path(override)
        # Hermes sets HERMES_HOME to the profile folder. Overflow and locks live
        # one level above profiles/, so unwrap .../hermes/profiles/<name>.
        if path.parent.name.lower() == "profiles":
            return path.parent.parent
        return path
    local = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local:
        return Path(local) / "hermes"
    return Path.home() / ".hermes"


def installed_profile_dir(name: str) -> Path:
    return hermes_home() / "profiles" / name


def resolve_profile_dir(start: Path | None = None) -> Path:
    """Walk up from *start* until a directory whose parent is named ``profiles``."""
    here = Path(start or Path(__file__)).resolve()
    cursor = here if here.is_dir() else here.parent
    for candidate in (cursor, *cursor.parents):
        if candidate.parent.name.lower() == "profiles":
            return candidate
    raise ProfileError(
        f"cannot derive profile from {here}; expected .../profiles/<name>/..."
    )


def resolve_profile_name(start: Path | None = None) -> str:
    return resolve_profile_dir(start).name


def workspace_dir(profile_dir: Path) -> Path:
    path = profile_dir / "workspace"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_input_path(
    raw: str | Path,
    *,
    profile_dir: Path,
    cwd: Path | None = None,
) -> Path:
    """Resolve a user/skill path, tolerating a doubled ``workspace/workspace`` prefix.

    Terminal cwd is already the profile workspace, so skills that still write
    ``workspace/overflow/...`` resolve under workspace once. Absolute paths must
    stay under this profile or the shared Hermes inbound media cache. A real
    stranded file under ``workspace/workspace/...`` is kept if it exists.
    """
    text = str(raw or "").strip()
    if not text:
        raise ProfileError("path is empty")
    base = Path(cwd) if cwd is not None else Path.cwd()
    candidate = Path(text)
    if not candidate.is_absolute():
        # Relative workspace/foo with cwd already workspace → foo
        parts_rel = candidate.parts
        if (
            parts_rel
            and parts_rel[0].lower() == "workspace"
            and base.name.lower() == "workspace"
        ):
            candidate = Path(*parts_rel[1:]) if len(parts_rel) > 1 else Path(".")
        candidate = (base / candidate).resolve()
    else:
        candidate = candidate.resolve()

    # Prefer the path as given when it exists (keeps stranded workspace/workspace).
    # Only collapse a missing doubled path to the single-workspace form.
    if not candidate.is_file() and not candidate.is_dir():
        parts = list(candidate.parts)
        collapsed: list[str] = []
        i = 0
        while i < len(parts):
            if (
                i + 1 < len(parts)
                and parts[i].lower() == "workspace"
                and parts[i + 1].lower() == "workspace"
            ):
                collapsed.append(parts[i])
                i += 2
                continue
            collapsed.append(parts[i])
            i += 1
        if collapsed != parts:
            candidate = Path(*collapsed)

    allowed_roots = [
        profile_dir.resolve(),
        hermes_home().resolve() / "media_cache",
        hermes_home().resolve() / "audio_cache",
    ]
    for root in allowed_roots:
        try:
            candidate.relative_to(root)
            return candidate
        except ValueError:
            continue
    raise ProfileError(f"path outside this profile: {candidate}")
