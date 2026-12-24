import pytest

from lib.mail import FollowupStore


def test_stores_message_id_not_uid(tmp_path):
    store = FollowupStore(tmp_path / "followups.json")
    row = store.add(
        message_id="<abc@mail.example.com>",
        subject="Permit drawings",
        counterpart="ada@example.com",
        due="2026-11-03",
    )
    assert row["message_id"] == "<abc@mail.example.com>"
    listed = store.list()
    assert listed[0]["message_id"] == "<abc@mail.example.com>"
    assert "uid" not in listed[0]


def test_rejects_numeric_imap_uid(tmp_path):
    store = FollowupStore(tmp_path / "followups.json")
    with pytest.raises(ValueError, match="Message-ID"):
        store.add(message_id="18422", subject="x", counterpart="a@b.c", due="2026-11-01")


def test_replaces_same_message_id(tmp_path):
    store = FollowupStore(tmp_path / "followups.json")
    store.add(message_id="<one@x>", subject="first", counterpart="a@b.c", due="2026-11-01")
    store.add(message_id="<one@x>", subject="second", counterpart="a@b.c", due="2026-11-02")
    assert len(store.list()) == 1
    assert store.list()[0]["subject"] == "second"
    assert store.list()[0]["mailbox"] == "personal"


def test_same_message_id_on_other_mailbox_is_kept(tmp_path):
    store = FollowupStore(tmp_path / "followups.json")
    store.add(
        message_id="<one@x>",
        subject="personal",
        counterpart="a@b.c",
        due="2026-11-01",
        mailbox="personal",
    )
    store.add(
        message_id="<one@x>",
        subject="work",
        counterpart="a@b.c",
        due="2026-11-02",
        mailbox="professional",
    )
    assert len(store.list()) == 2
    boxes = {row["mailbox"] for row in store.list()}
    assert boxes == {"personal", "professional"}
