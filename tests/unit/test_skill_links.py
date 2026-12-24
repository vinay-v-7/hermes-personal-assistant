"""Every link and every references/ path in every SKILL.md must point at a file that exists."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILLS = sorted((ROOT / "hermes" / "skills").glob("*/SKILL.md"))
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
REF_PATH = re.compile(r"(?:\.\./)*references/[A-Za-z0-9_.-]+\.md")


def targets(text: str) -> set[str]:
    found = set()
    for raw in MD_LINK.findall(text):
        if raw.startswith(("http://", "https://", "mailto:", "#")):
            continue
        found.add(raw.split("#", 1)[0])
    found.update(REF_PATH.findall(text))
    return found


def test_skill_files_are_found():
    assert len(SKILLS) == 23


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_every_link_points_to_a_file(skill):
    missing = []
    for target in sorted(targets(skill.read_text(encoding="utf-8"))):
        if not (skill.parent / target).resolve().is_file():
            missing.append(target)
    assert missing == []
