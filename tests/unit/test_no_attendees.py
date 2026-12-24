import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (ROOT / "scripts",)
ATTENDEES_ASSIGN = re.compile(r"""['"]attendees['"]\s*:""")
DELETE_EVENT = re.compile(r"""events\(\)\s*\.\s*delete\(""")


def test_no_attendees_assignment_in_scripts():
    hits: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if ATTENDEES_ASSIGN.search(text):
                hits.append(str(path.relative_to(ROOT)))
    assert hits == []


def test_no_calendar_delete_in_scripts():
    hits: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if DELETE_EVENT.search(text) or "event delete" in text.lower():
                hits.append(str(path.relative_to(ROOT)))
    assert hits == []


def test_calendartool_has_no_delete_command():
    text = (ROOT / "scripts" / "runtime" / "calendartool.py").read_text(encoding="utf-8")
    assert 'add_parser("delete")' not in text
    assert "sub.add_parser(\"delete\")" not in text
