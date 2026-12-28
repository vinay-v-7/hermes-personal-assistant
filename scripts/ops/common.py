"""Shared helpers for the ops scripts.

Programs are always run from argument lists, never from shell strings.
Every script here acts only on the people listed in assistant.toml.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[2]
RUNTIME = REPO / "scripts" / "runtime"
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

from lib import settings  # noqa: E402
from lib.profile import hermes_home  # noqa: E402

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DEFAULT_BOARD_PORT = 8781
DEFAULT_HTTPS_PORT = 8443

Runner = Callable[..., Any]


def people() -> list[dict[str, Any]]:
    return list(settings.load()["people"])


def keeper_on() -> bool:
    return bool(settings.context_keeper()["enabled"])


def profile_dir(slug: str) -> Path:
    return hermes_home() / "profiles" / slug


def assistant_dir() -> Path:
    return hermes_home() / "assistant"


def python_cmd() -> str:
    """The venv Python as a path relative to a profile's workspace (where skills run)."""
    return "../../../assistant/venv/Scripts/python.exe" if os.name == "nt" else "../../../assistant/venv/bin/python"


def venv_python() -> Path:
    """The same venv Python, as an absolute path (used by cron, services and healthcheck)."""
    return assistant_dir() / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def hermes_bin() -> str:
    try:
        from lib.cron_reminder import hermes_bin as found

        return found()
    except Exception:
        return "hermes"  # only for printing a dry run; a real run fails clearly later


def display(argv: list[str]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline([str(a) for a in argv])
    return " ".join("'" + str(a).replace("'", "'\\''") + "'" for a in argv)


def run(argv: list[str], *, dry_run: bool, runner: Runner = subprocess.run, may_fail: bool = False) -> int:
    """Run one program. In a dry run, print the command only."""
    if dry_run:
        print(f"would run: {display(argv)}")
        return 0
    result = runner(argv, check=False)
    code = int(result.returncode)
    if code and not may_fail:
        print(f"failed (exit {code}): {argv[0]} {argv[1] if len(argv) > 1 else ''}".rstrip())
    return code


def query(argv: list[str], runner: Runner = subprocess.run) -> tuple[int, str]:
    """Read-only call. Always runs, even in a dry run."""
    result = runner(argv, capture_output=True, text=True, check=False)
    return int(result.returncode), str(getattr(result, "stdout", "") or "")


def board_port(slug: str) -> int:
    row = settings.person(slug)
    return int(os.environ.get("BOARD_PORT") or row.get("board_port") or DEFAULT_BOARD_PORT)


def board_https_port(slug: str) -> int:
    row = settings.person(slug)
    return int(row.get("board_https_port") or DEFAULT_HTTPS_PORT)


def general_language() -> str:
    return str((settings.load().get("general") or {}).get("language") or "en")


def check_home_exists(slug: str) -> bool:
    if profile_dir(slug).is_dir():
        return True
    print(f"profile {slug} not found at {profile_dir(slug)}. Run python setup_assistant.py first.")
    return False
