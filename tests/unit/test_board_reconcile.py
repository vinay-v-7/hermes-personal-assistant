from datetime import timedelta
from pathlib import Path

from lib.clock import now_local
from lib import board_reconcile, reminders, shared_store


def _profiles(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    people = {}
    for name, token in (("person1", "t1"), ("person2", "t2")):
        profile = home / "profiles" / name
        (profile / "workspace").mkdir(parents=True)
        (profile / ".env").write_text(
            f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_HOME_CHANNEL={name}\n",
            encoding="utf-8",
        )
        people[name] = profile
    notes = []
    monkeypatch.setattr(
        board_reconcile,
        "_notify_self",
        lambda profile_dir, text: notes.append((Path(profile_dir).name, text)),
    )
    monkeypatch.setattr(
        reminders,
        "schedule_reminder_cron",
        lambda *a, **k: {"ok": True},
    )
    monkeypatch.setattr(
        board_reconcile,
        "_upsert_calendar_copy",
        lambda *a, **k: "cal-stub",
    )
    monkeypatch.setattr(board_reconcile, "_safe_mark", lambda *a, **k: None)
    return people, notes


def test_person1_reminder_for_person2_stays_isolated(tmp_path, monkeypatch):
    people, notes = _profiles(tmp_path, monkeypatch)
    when = (now_local() + timedelta(hours=3)).isoformat(timespec="seconds")
    item = shared_store.add_item(
        "reminder",
        {"title": "Buy milk", "assignee": "person2", "at": when},
        by="person1",
    )
    env_reads = []
    from lib import envfile

    real = envfile.load_dotenv

    def wrapped(path):
        env_reads.append(Path(path))
        return real(path)

    # notify is stubbed; still assert person1 workspace untouched after person2 reconcile.
    result = board_reconcile.reconcile(people["person2"])
    assert item["id"] in result["applied"]
    outbox = people["person2"] / "workspace" / "cron-outbox" / f"shared-{item['id']}.json"
    assert outbox.is_file()
    assert not (people["person1"] / "workspace" / "cron-outbox").exists() or not list(
        (people["person1"] / "workspace" / "cron-outbox").glob("*.json")
    )
    assert any("Buy milk" in text for _, text in notes)
    assert all(name == "person2" for name, _ in notes)
    # person1 workspace tasks stay empty
    assert not (people["person1"] / "workspace" / "tasks.json").exists()
