"""Checks on this computer: Python, Git, Hermes Agent and its flags, the venv, and profiles."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

import common as C

REPO = C.REPO
REQUIRED_CRON_FLAGS = ("--no-agent", "--script", "--workdir", "--interpreter")
INSTALL = {
    "nt": "iex (irm https://hermes-agent.nousresearch.com/install.ps1)",
    "posix": "curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash",
}


def which(name: str) -> str | None:
    return shutil.which(name)


def python_ok() -> bool:
    return sys.version_info >= (3, 11)


def find_hermes() -> str | None:
    if which("hermes") or os.environ.get("HERMES_BIN"):
        return C.hermes_bin()
    return None


def install_command() -> str:
    return INSTALL["nt" if os.name == "nt" else "posix"]


def missing_cron_flags(hermes: str, runner: Callable[..., Any]) -> list[str]:
    code, text = C.query([hermes, "cron", "create", "--help"], runner)
    if code:
        return ["cron create --help (it failed)"]
    return [flag for flag in REQUIRED_CRON_FLAGS if flag not in text]


def supports_isolated_auth(hermes: str, runner: Callable[..., Any]) -> bool:
    code, text = C.query([hermes, "profile", "create", "--help"], runner)
    return code == 0 and "--isolated-auth" in text


def ensure_profile(slug: str, *, hermes: str, runner, dry_run: bool, created: list[str], isolated: bool, confirm, say) -> bool:
    """Create the profile, or keep an existing one. An existing profile this setup did not make needs a yes."""
    profile = C.profile_dir(slug)
    if profile.is_dir():
        if slug in created:
            return True
        return confirm(f"A Hermes profile named {slug} already exists and this setup did not make it. Use it?")
    argv = [hermes, "profile", "create", slug, "--no-skills"]
    if isolated:
        argv.append("--isolated-auth")
    if dry_run:
        say(f"would create the Hermes profile {slug}")
        return True
    if C.run(argv, dry_run=False, runner=runner) == 0:
        created.append(slug)
        return True
    return False


def ensure_venv(*, dry_run: bool, runner, say) -> bool:
    py = C.venv_python()
    if py.exists():
        return True
    if dry_run:
        say(f"would create the virtual environment at {py.parents[1]} and install requirements.txt")
        return True
    if C.run([sys.executable, "-m", "venv", str(py.parents[1])], dry_run=False, runner=runner) != 0:
        return False
    return C.run([str(py), "-m", "pip", "install", "-r", str(REPO / "requirements.txt")], dry_run=False, runner=runner) == 0
