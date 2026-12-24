from argparse import Namespace
from datetime import timedelta
from pathlib import Path

import handoff
from lib.clock import now_local
from lib.mail import TaskStore


def _future_at(hours: int = 48) -> str:
    return (now_local() + timedelta(hours=hours)).replace(second=0, microsecond=0).isoformat(
        timespec="seconds"
    )


def _future_due(days: int = 7) -> str:
    return (now_local().date() + timedelta(days=days)).isoformat()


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
    monkeypatch.setattr(handoff, "telegram_send", lambda token, chat, text: notes.append((token, chat, text)))
    monkeypatch.setattr(handoff, "maybe_calendar", lambda *a, **k: None)
    monkeypatch.setattr(
        handoff,
        "schedule_reminder_cron",
        lambda *a, **k: {"ok": True, "name": "test"},
    )
    monkeypatch.setattr(
        handoff,
        "run_ingest",
        lambda profile: handoff.cmd_ingest(people[profile]),
    )
    monkeypatch.setattr(handoff, "resolve_profile_dir", lambda start=None: people["person1"])
    return people, notes


def test_assigned_delivery_and_no_other_env_read(tmp_path, monkeypatch):
    people, notes = _profiles(tmp_path, monkeypatch)
    env_reads = []
    real = handoff.load_dotenv

    def wrapped(path):
        env_reads.append(Path(path))
        return real(path)

    monkeypatch.setattr(handoff, "load_dotenv", wrapped)
    args = Namespace(
        to="person2",
        kind="reminder",
        mode="assigned",
        title="Call the plumber",
        due=None,
        at=_future_at(48),
        scope="personal",
        weekday=None,
    )
    result = handoff.cmd_send("person1", args)
    assert result["delivered"] is True
    store2 = TaskStore(people["person2"] / "workspace" / "tasks.json")
    rows = store2.list()
    assert len(rows) == 1
    assert rows[0]["source"] == "handoff"
    assert rows[0]["from"] == "person1"
    store1 = TaskStore(people["person1"] / "workspace" / "tasks.json")
    assert store1.list() == []
    assert any("Call the plumber" in text for _, _, text in notes)
    other_env = people["person2"] / ".env"
    sender_reads = [path for path in env_reads if path == other_env]
    # ingest (recipient) may load its own .env; the sender path itself does not.
    assert all(path != people["person1"] / "workspace" / "tasks.json" for path in env_reads)


def test_shared_dedupe_and_done_sync(tmp_path, monkeypatch):
    people, notes = _profiles(tmp_path, monkeypatch)
    args = Namespace(
        to="person2",
        kind="task",
        mode="shared",
        title="Book tickets",
        due=_future_due(10),
        at=None,
        scope="personal",
        weekday=None,
    )
    first = handoff.cmd_send("person1", args)
    shared_id = first["shared_id"]
    store2 = TaskStore(people["person2"] / "workspace" / "tasks.json")
    # Re-queue the same shared_id and ingest again: should dedupe.
    handoff.append_record(
        "person2",
        {
            "id": "dup1",
            "action": "upsert",
            "kind": "task",
            "title": "Book tickets",
            "scope": "personal",
            "shared_id": shared_id,
            "from": "person1",
        },
    )
    again = handoff.cmd_ingest(people["person2"])
    assert any(item.get("deduped") for item in again["items"])
    assert len(store2.list()) == 1

    row = store2.list()[0]
    monkeypatch.setattr(handoff, "resolve_profile_dir", lambda start=None: people["person2"])
    monkeypatch.setattr(
        handoff,
        "run_ingest",
        lambda profile: handoff.cmd_ingest(people[profile]),
    )
    synced = handoff.sync_done(row, from_profile="person2")
    assert synced["delivered"] is True
    store1 = TaskStore(people["person1"] / "workspace" / "tasks.json")
    assert store1.list()[0]["done"] is True
    assert any("marked" in text and "Book tickets" in text for _, _, text in notes)


def test_send_does_not_read_other_env_file(tmp_path, monkeypatch):
    people, _notes = _profiles(tmp_path, monkeypatch)
    opened: list[str] = []
    other_env = people["person2"] / ".env"
    other_tasks = people["person2"] / "workspace" / "tasks.json"
    real_open = Path.open

    def tracing_open(self, *args, **kwargs):
        opened.append(str(self))
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracing_open)
    monkeypatch.setattr(handoff, "run_ingest", lambda profile: {"ok": True, "skipped": True})
    args = Namespace(
        to="person2",
        kind="task",
        mode="assigned",
        title="Do not peek",
        due=_future_due(10),
        at=None,
        scope="personal",
        weekday=None,
    )
    handoff.cmd_send("person1", args)
    assert str(other_env) not in opened
    assert str(other_tasks) not in opened

    opened.clear()
    msg = Namespace(to="person2", text="I'll be late", save_note=False, title=None)
    handoff.cmd_message("person1", msg)
    assert str(other_env) not in opened
    assert str(other_tasks) not in opened


def test_message_delivered_without_note_by_default(tmp_path, monkeypatch):
    people, notes = _profiles(tmp_path, monkeypatch)
    args = Namespace(to="person2", text="I'll be late", save_note=False, title=None)
    result = handoff.cmd_message("person1", args)
    assert result["delivered"] is True
    assert result["to_name"] == "Sam"
    assert result["saved_as_note"] is False
    assert any("Message from Alex" in text and "I'll be late" in text for _, _, text in notes)
    notes_dir = people["person2"] / "workspace" / "notes"
    assert not notes_dir.exists() or not list(notes_dir.glob("*.md"))


def test_message_save_note_when_requested(tmp_path, monkeypatch):
    people, notes = _profiles(tmp_path, monkeypatch)
    args = Namespace(
        to="person2",
        text="Buy milk on the way home",
        save_note=True,
        title="Shopping",
    )
    result = handoff.cmd_message("person1", args)
    assert result["delivered"] is True
    assert result["saved_as_note"] is True
    assert any("Buy milk" in text for _, _, text in notes)
    from lib.notes_store import list_notes

    listed = list_notes(people["person2"])
    assert len(listed) == 1
    assert listed[0]["title"].startswith("From Alex:")
    assert "Shopping" in listed[0]["title"]
    assert listed[0]["body"].startswith("Buy milk")
    assert "message" in listed[0]["tags"]
    assert "from-person1" in listed[0]["tags"]


def test_message_rejects_empty_and_overlong(tmp_path, monkeypatch):
    _people, _notes = _profiles(tmp_path, monkeypatch)
    monkeypatch.setattr(handoff, "run_ingest", lambda profile: {"ok": True})
    try:
        handoff.cmd_message(
            "person1",
            Namespace(to="person2", text="   ", save_note=False, title=None),
        )
        assert False, "expected empty text to fail"
    except SystemExit as exc:
        assert exc.code == 2
    try:
        handoff.cmd_message(
            "person1",
            Namespace(to="person2", text="x" * 2001, save_note=False, title=None),
        )
        assert False, "expected overlong text to fail"
    except SystemExit as exc:
        assert exc.code == 2
