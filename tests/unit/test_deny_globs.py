"""The deny list: one file, and the forms the assistant must block or allow.

Matching uses fnmatch, not Hermes's own matcher. Hermes may match in ways this test cannot see,
so this test checks the list's intent. The live check belongs to a person's own install, not to CI.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DENY_FILE = ROOT / "hermes" / "deny-globs.txt"
SKILLS = ROOT / "hermes" / "skills"

SUBMIT_LINE = re.compile(r"python\s+\S*overflow\.py\s+submit[^\n`]+", re.IGNORECASE)
WRAPPER = re.compile(r"^\s*(?:cmd(?:\.exe)?\s+/c|bash\s+-lc|sh\s+-c|powershell\s+-command)\s+", re.IGNORECASE)
SEPARATOR = re.compile(r"&&|\|\||;|\|")

MUST_DENY = [
    "claude -p x",
    "claude",
    "agent -p x",
    "agent.cmd -p x",
    "cursor-agent.cmd -p x",
    r"C:\Users\you\.local\bin\claude.exe -p x",
    "cmd /c claude -p x",
    "bash -lc 'claude -p x'",
    "true && agent -p x",
    "agy -p x",
    "agy.exe -p x",
    "bash -lc 'agy -p x'",
    "/usr/local/bin/agy -p x",
]


def deny_globs() -> list[str]:
    lines = DENY_FILE.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def parts(command: str):
    text = WRAPPER.sub("", command.strip()).replace("'", "").replace('"', "")
    for piece in SEPARATOR.split(text):
        if piece.strip():
            yield piece.strip()


def denied_by(command: str, globs: list[str]) -> str | None:
    for piece in parts(command):
        for glob in globs:
            if fnmatch.fnmatchcase(piece.lower(), glob.lower()):
                return glob
    return None


def skill_submit_commands() -> list[str]:
    cmds: list[str] = []
    for path in SKILLS.rglob("SKILL.md"):
        for m in SUBMIT_LINE.finditer(path.read_text(encoding="utf-8")):
            cmds.append(m.group(0).strip().rstrip("`"))
    cmds.append(
        'python scripts/overflow.py submit --tool claude --kind article '
        '--prompt-file workspace/research/LAST.md '
        '--followup "Claude can polish this; the agent stays offline."'
    )
    return cmds


def test_deny_file_exists_with_the_known_entries():
    globs = deny_globs()
    assert len(globs) == 32
    assert "claude *" in globs
    assert "agent *" in globs
    assert "cursor-agent *" in globs
    assert "agy *" in globs
    assert "*--yolo*" in globs
    assert "*claude *" not in globs
    assert "*agent *" not in globs


def test_direct_cli_is_denied():
    globs = deny_globs()
    for cmd in MUST_DENY:
        assert denied_by(cmd, globs) is not None, f"{cmd!r} was not denied"


def test_overflow_submit_is_not_denied():
    globs = deny_globs()
    cmds = skill_submit_commands()
    assert cmds, "no overflow.py submit examples found in skills"
    for cmd in cmds:
        assert denied_by(cmd, globs) is None, f"{cmd!r} was denied"
