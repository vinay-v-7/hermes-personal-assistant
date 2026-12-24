"""Files the setup flow writes: state, settings, SOUL.md and .env. Secrets are written, never printed."""

from __future__ import annotations

import json
import os
import shutil
import time
import tomllib
from pathlib import Path
from typing import Any

import common as C
from lib import settings

STATE_NAME = "setup-state.json"


def atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    """Back up the old file (same folder, same permissions), then replace it in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{stamp}"))
    tmp = path.with_name(f"{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if mode is None else mode)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    if mode is not None and os.name != "nt":
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def set_env_values(path: Path, values: dict[str, str]) -> None:
    """Change or add KEY=value lines and keep every other line. Values never leave this function."""
    for key, value in values.items():
        if "\n" in value or "\r" in value or not value:
            raise ValueError(f"{key} is empty or has a line break")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, seen = [], set()
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in values:
            out.append(f"{key}={values[key]}")
            seen.add(key)
        else:
            out.append(line)
    out += [f"{key}={value}" for key, value in values.items() if key not in seen]
    atomic_write(path, "\n".join(out) + "\n", mode=0o600)


# ---------- state ----------

def state_path() -> Path:
    return C.assistant_dir() / STATE_NAME


def load_state() -> dict[str, Any]:
    path = state_path()
    if not path.exists():
        return {"done": {}, "profiles_created": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("done", {})
    data.setdefault("profiles_created", [])
    return data


def save_state(state: dict[str, Any]) -> None:
    atomic_write(state_path(), json.dumps(state, indent=2) + "\n")


# ---------- settings ----------

def load_settings() -> dict[str, Any]:
    path = settings.settings_path()
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_settings(data: dict[str, Any]) -> None:
    text = toml_dump(data)
    settings.check(tomllib.loads(text))  # refuse to write a file the app would reject
    atomic_write(settings.settings_path(), text)


def _is_table(value: Any) -> bool:
    return isinstance(value, dict) or (isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value))


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_scalar(v) for v in value) + "]"
    raise TypeError(f"cannot write {type(value).__name__} to settings")


def toml_dump(data: dict[str, Any]) -> str:
    """Write the settings shapes this app uses: scalars, lists, tables and arrays of tables."""
    out: list[str] = []

    def emit_scalars(table: dict[str, Any]) -> None:
        for key, value in table.items():
            if not _is_table(value):
                out.append(f"{key} = {_scalar(value)}")

    emit_scalars(data)
    if out:
        out.append("")

    def walk(prefix: str, table: dict[str, Any]) -> None:
        for key, value in table.items():
            if not _is_table(value):
                continue
            name = f"{prefix}.{key}" if prefix else key
            items = [value] if isinstance(value, dict) else value
            for item in items:
                out.append(f"[[{name}]]" if isinstance(value, list) else f"[{name}]")
                emit_scalars(item)
                out.append("")
                walk(name, item)

    walk("", data)
    return "\n".join(out).rstrip() + "\n"


# ---------- .env ----------

def env_path(slug: str):
    return C.profile_dir(slug) / ".env"
