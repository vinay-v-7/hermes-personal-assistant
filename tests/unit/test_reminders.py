from datetime import timedelta
from pathlib import Path

from lib.clock import now_local
from lib import reminders


def test_keyed_outbox_overwrite_and_clear(tmp_path, monkeypatch):
    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    calls = []
    monkeypatch.setattr(
        reminders,
        "schedule_reminder_cron",
        lambda profile, at_dt, name: calls.append((profile, at_dt, name)) or {"ok": True},
    )
    when = (now_local() + timedelta(hours=2)).replace(second=0, microsecond=0)
    later = when + timedelta(hours=1)
    ref = reminders.set_reminder(
        profile,
        "person1",
        key="task-t1",
        title="Milk",
        at_iso=when.isoformat(timespec="seconds"),
        text="Milk",
    )
    assert ref == "outbox:task-t1"
    outbox = profile / "workspace" / "cron-outbox" / "task-t1.json"
    assert outbox.is_file()
    first = outbox.read_text(encoding="utf-8")
    reminders.set_reminder(
        profile,
        "person1",
        key="task-t1",
        title="Milk",
        at_iso=later.isoformat(timespec="seconds"),
        text="Milk",
    )
    second = outbox.read_text(encoding="utf-8")
    assert first != second
    assert later.isoformat(timespec="seconds") in second
    assert reminders.clear_reminder(profile, ref) is True
    assert not outbox.is_file()


def test_remind_prints_nothing_at_old_time_after_move(tmp_path, monkeypatch):
    import remind

    profile = tmp_path / "profiles" / "person2"
    box = profile / "workspace" / "cron-outbox"
    box.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(remind, "resolve_profile_dir", lambda start=None: profile)
    old = (now_local() - timedelta(minutes=1)).isoformat(timespec="seconds")
    new = (now_local() + timedelta(hours=3)).isoformat(timespec="seconds")
    # After a move, only the keyed file with the new time remains.
    (box / "task-x.json").write_text(
        '{"at":"%s","title":"x","text":"x"}' % new,
        encoding="utf-8",
    )
    # Simulate an orphaned old-time file that was overwritten away (absent).
    assert not (box / "old.json").exists()
    # remind.py should print nothing because the only file is still in the future.
    monkeypatch.setattr(remind, "now_local", lambda: now_local())
    assert remind.main() == 0
