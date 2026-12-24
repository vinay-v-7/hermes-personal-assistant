"""Install, start, stop, check and remove a background service on Windows, macOS or Linux.

Each adapter builds a Plan: files to write, commands to run, and files to delete.
Plans are built as text first, so tests can check them without running anything.
Commands are always argument lists. No shell strings, no funnel.
"""

from __future__ import annotations

import os
import plistlib
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import common as C

ACTIONS = ("install", "start", "stop", "status", "remove")


@dataclass
class Service:
    label: str               # unique name, e.g. hermes-assistant-board-person1
    argv: list[str]          # program and arguments to keep running
    workdir: Path
    description: str = ""


@dataclass
class Plan:
    files: dict[Path, str] = field(default_factory=dict)
    commands: list[tuple[list[str], bool]] = field(default_factory=list)  # (argv, may_fail)
    remove: list[Path] = field(default_factory=list)


def current_system() -> str:
    if os.name == "nt":
        return "windows"
    return "macos" if os.uname().sysname == "Darwin" else "linux"


def _windows_argv(argv: list[str]) -> list[str]:
    """Use pythonw.exe so the service has no console window."""
    first = argv[0]
    if first.lower().endswith("python.exe"):
        return [first[: -len("python.exe")] + "pythonw.exe", *argv[1:]]
    return list(argv)


def plan_windows(action: str, svc: Service, home: Path | None = None) -> Plan:
    argv = _windows_argv(svc.argv)
    command = f'cmd /c cd /d "{svc.workdir}" && {subprocess.list2cmdline(argv)}'
    task = ["/TN", svc.label]
    p = Plan()
    if action == "install":
        p.commands.append((["schtasks", "/Create", *task, "/TR", command, "/SC", "ONLOGON", "/RL", "LIMITED", "/F"], False))
    elif action == "start":
        p.commands.append((["schtasks", "/Run", *task], False))
    elif action == "stop":
        p.commands.append((["schtasks", "/End", *task], False))
    elif action == "status":
        p.commands.append((["schtasks", "/Query", *task], False))
    elif action == "remove":
        p.commands.append((["schtasks", "/End", *task], True))
        p.commands.append((["schtasks", "/Delete", *task, "/F"], True))
    return p


def plan_macos(action: str, svc: Service, home: Path | None = None) -> Plan:
    home = home or Path.home()
    uid = os.getuid() if hasattr(os, "getuid") else 0
    domain = f"gui/{uid}"
    unit = home / "Library" / "LaunchAgents" / f"{svc.label}.plist"
    target = f"{domain}/{svc.label}"
    p = Plan()
    if action == "install":
        body = {
            "Label": svc.label,
            "ProgramArguments": svc.argv,
            "WorkingDirectory": str(svc.workdir),
            "RunAtLoad": True,
            "KeepAlive": False,
        }
        p.files[unit] = plistlib.dumps(body).decode("utf-8")
        p.commands.append((["launchctl", "bootout", target], True))  # replace an old copy
        p.commands.append((["launchctl", "bootstrap", domain, str(unit)], False))
    elif action == "start":
        p.commands.append((["launchctl", "kickstart", "-k", target], False))
    elif action == "stop":
        p.commands.append((["launchctl", "kill", "TERM", target], False))
    elif action == "status":
        p.commands.append((["launchctl", "print", target], False))
    elif action == "remove":
        p.commands.append((["launchctl", "bootout", target], True))
        p.remove.append(unit)
    return p


def _systemd_quote(arg: str) -> str:
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'


def plan_linux(action: str, svc: Service, home: Path | None = None) -> Plan:
    home = home or Path.home()
    unit = home / ".config" / "systemd" / "user" / f"{svc.label}.service"
    name = f"{svc.label}.service"
    p = Plan()
    if action == "install":
        text = "\n".join([
            "[Unit]",
            f"Description={svc.description or svc.label}",
            "",
            "[Service]",
            "ExecStart=" + " ".join(_systemd_quote(a) for a in svc.argv),
            f"WorkingDirectory={svc.workdir}",
            "Restart=on-failure",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ])
        p.files[unit] = text
        p.commands.append((["systemctl", "--user", "daemon-reload"], False))
        p.commands.append((["systemctl", "--user", "enable", "--now", name], False))
    elif action == "start":
        p.commands.append((["systemctl", "--user", "start", name], False))
    elif action == "stop":
        p.commands.append((["systemctl", "--user", "stop", name], False))
    elif action == "status":
        p.commands.append((["systemctl", "--user", "status", name], True))
    elif action == "remove":
        p.commands.append((["systemctl", "--user", "disable", "--now", name], True))
        p.remove.append(unit)
        p.commands.append((["systemctl", "--user", "daemon-reload"], True))
    return p


ADAPTERS = {"windows": plan_windows, "macos": plan_macos, "linux": plan_linux}


def plan(action: str, svc: Service, system: str | None = None, home: Path | None = None) -> Plan:
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action}")
    adapter = ADAPTERS[system or current_system()]
    result = adapter(action, svc, home)
    for argv, _ in result.commands:
        if "funnel" in [a.lower() for a in argv]:
            raise ValueError("funnel is never allowed")
    return result


def execute(p: Plan, *, dry_run: bool, runner=subprocess.run) -> int:
    """Write the files, run the commands, delete the files. Returns the first hard failure."""
    status = 0
    for path, text in p.files.items():
        if dry_run:
            print(f"would write {path}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    for argv, may_fail in p.commands:
        code = C.run(argv, dry_run=dry_run, runner=runner, may_fail=may_fail)
        if code and not may_fail:
            status = code
    for path in p.remove:
        if dry_run:
            print(f"would delete {path}")
        elif path.exists():
            path.unlink()
    return status

