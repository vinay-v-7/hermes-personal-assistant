from datetime import datetime, timedelta

from lib.mail import TaskStore, email_task_title
import pytest
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def test_upsert_creates_email_task(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    when = datetime(2026, 11, 1, 18, 40, tzinfo=IST)
    row = store.upsert_email(
        message_id="<abc@mail.example.com>",
        subject="Permit drawings",
        counterpart="ada@example.com",
        mailbox="personal",
        when=when,
    )
    assert row is not None
    assert row["id"] == "t-20261101-1"
    assert row["title"] == "Reply: Permit drawings"
    assert row["source"] == "email"
    assert row["mailbox"] == "personal"
    assert row["done"] is False
    assert row["_upsert"] == "created"
    assert len(store.list()) == 1


def test_upsert_dedups_same_mailbox_and_message_id(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.upsert_email(
        message_id="<one@x>",
        subject="first",
        counterpart="a@b.c",
        mailbox="personal",
    )
    store.upsert_email(
        message_id="<one@x>",
        subject="second",
        counterpart="a@b.c",
        mailbox="personal",
        due="2026-11-04",
    )
    rows = store.list()
    assert len(rows) == 1
    assert rows[0]["title"] == "Reply: second"
    assert rows[0]["due"] == "2026-11-04"


def test_same_message_id_can_exist_on_both_mailboxes(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.upsert_email(
        message_id="<shared@x>",
        subject="personal copy",
        counterpart="a@b.c",
        mailbox="personal",
    )
    store.upsert_email(
        message_id="<shared@x>",
        subject="work copy",
        counterpart="a@b.c",
        mailbox="professional",
    )
    assert len(store.list()) == 2


def test_upsert_does_not_revive_done(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.upsert_email(
        message_id="<done@x>",
        subject="old",
        counterpart="a@b.c",
        mailbox="professional",
    )
    rows = store.list()
    rows[0]["done"] = True
    store._save(rows)
    assert store.upsert_email(
        message_id="<done@x>",
        subject="again",
        counterpart="a@b.c",
        mailbox="professional",
    ) is None
    assert store.list()[0]["title"] == "Reply: old"
    assert store.list()[0]["done"] is True


def test_upsert_skips_numeric_imap_uid(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    assert store.upsert_email(
        message_id="18422",
        subject="uid",
        counterpart="a@b.c",
        mailbox="personal",
    ) is None
    assert store.list() == []


def test_email_task_title_caps_and_prefix():
    assert email_task_title("Reply: already") == "Reply: already"
    assert email_task_title("").startswith("Reply")


def test_done_at_delete_stamp_and_purge(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    when = datetime(2026, 9, 1, 12, 0, tzinfo=IST)
    row = store.add_manual(title="old done", scope="personal", when=when)
    done_when = datetime(2026, 9, 2, 12, 0, tzinfo=IST)
    marked = store.mark_done(row["id"], when=done_when)
    assert marked["done"] is True
    assert marked["done_at"] == done_when.isoformat()

    # Missing done_at stamped at scan time, not created time.
    rows = store.list()
    rows.append(
        {
            "id": "t-legacy-1",
            "title": "legacy",
            "done": True,
            "created": "2026-01-01T00:00:00+05:30",
        }
    )
    store._save(rows)
    stamp = datetime(2026, 11, 3, 10, 0, tzinfo=IST)
    assert store.stamp_missing_done_at(stamp) == 1
    legacy = next(r for r in store.list() if r["id"] == "t-legacy-1")
    assert legacy["done_at"] == stamp.isoformat()

    day59 = stamp - timedelta(days=59)
    day61 = stamp - timedelta(days=61)
    rows = store.list()
    for row in rows:
        if row["title"] == "old done":
            row["done_at"] = day61.isoformat()
        if row["id"] == "t-legacy-1":
            row["done_at"] = day59.isoformat()
    store._save(rows)
    removed = store.purge_done(stamp - timedelta(days=60))
    assert [r["title"] for r in removed] == ["old done"]
    left = {r["title"] for r in store.list()}
    assert "legacy" in left
    assert "old done" not in left

    gone = store.delete("t-legacy-1")
    assert gone["title"] == "legacy"
    assert store.list() == []
