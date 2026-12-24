import subprocess
import sys
from datetime import datetime
from pathlib import Path

from feedback import add_entry, week_file
import pytest
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def test_week_rollover_on_monday(tmp_path):
    sunday = datetime(2026, 11, 1, 9, 0, tzinfo=IST)
    monday = datetime(2026, 11, 2, 9, 0, tzinfo=IST)
    first = add_entry(
        cr_type="bug",
        title="Sunday item",
        area="tasks",
        words="it broke",
        reporter="person2",
        when=sunday,
        root=tmp_path,
    )
    second = add_entry(
        cr_type="suggestion",
        title="Monday item",
        area="calendar",
        words="maybe this",
        reporter="person1",
        when=monday,
        root=tmp_path,
    )
    assert week_file(tmp_path, sunday).name == "CR-2026-W44.md"
    assert week_file(tmp_path, monday).name == "CR-2026-W45.md"
    assert first["id"] == "CR-2026-W44-01"
    assert second["id"] == "CR-2026-W45-01"
    assert week_file(tmp_path, sunday).is_file()
    assert week_file(tmp_path, monday).is_file()


def test_sequential_ids_same_week(tmp_path):
    when = datetime(2026, 11, 4, 9, 12, tzinfo=IST)
    first = add_entry(
        cr_type="bug",
        title="one",
        area="tasks",
        words="first",
        reporter="person2",
        when=when,
        root=tmp_path,
    )
    second = add_entry(
        cr_type="issue",
        title="two",
        area="tasks",
        words="second",
        reporter="person1",
        when=when,
        root=tmp_path,
    )
    assert first["id"] == "CR-2026-W45-01"
    assert second["id"] == "CR-2026-W45-02"
    text = Path(first["file"]).read_text(encoding="utf-8")
    assert "Reported by: person2 (Sam)" in text
    assert "Status: new" in text


CONCURRENT = r"""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, sys.argv[1])
from feedback import add_entry

add_entry(
    cr_type="bug",
    title="concurrent-" + sys.argv[3],
    area="tasks",
    words="race",
    reporter="person2",
    when=datetime(2026, 11, 4, 9, 12, tzinfo=ZoneInfo("Asia/Kolkata")),
    root=Path(sys.argv[2]),
)
print("ok", flush=True)
"""


def test_two_concurrent_writers(tmp_path):
    runtime = Path(__file__).resolve().parents[2] / "scripts" / "runtime"
    procs = []
    for i in range(2):
        procs.append(
            subprocess.Popen(
                [sys.executable, "-c", CONCURRENT, str(runtime), str(tmp_path), str(i)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
    for proc in procs:
        stdout, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, stderr
    text = (tmp_path / "CR-2026-W45.md").read_text(encoding="utf-8")
    assert "CR-2026-W45-01" in text
    assert "CR-2026-W45-02" in text
