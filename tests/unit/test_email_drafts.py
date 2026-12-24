import json
from datetime import datetime, timezone

import mailtool
from lib.mail import (

    DraftStore,
    match_draft_envelopes,
)


def _profile(tmp_path, env_text: str):
    profile = tmp_path / "profiles" / "person1"
    profile.mkdir(parents=True)
    (profile / ".env").write_text(env_text, encoding="utf-8")
    return profile


# A made-up 16-letter value, built here so the scan never sees a literal password.
PW = "abcd" * 4

BOTH_ENV = f"""
GMAIL_ADDRESS=me@example.com
GMAIL_APP_PASSWORD={PW}
GMAIL_PROFESSIONAL_ADDRESS=work@example.com
GMAIL_PROFESSIONAL_APP_PASSWORD={PW}
"""


def _envelope(account: str, *, actionable: bool = True, subject: str | None = None) -> dict:
    flags = ["unseen"] if actionable else ["seen"]
    return {
        "id": "11" if account == "personal" else "22",
        "message_id": f"<{account}@mail.example.com>",
        "from": f"{account}@example.com",
        "subject": subject or f"{account} subject",
        "date": datetime.now(timezone.utc).isoformat(),
        "flags": flags,
    }


def test_check_numbers_needs_reply_across_mailboxes(monkeypatch, tmp_path):
    profile = _profile(tmp_path, BOTH_ENV)

    def fake_himalaya(profile_dir, args, stdin=None):
        if args[0] == "envelope":
            account = args[args.index("-a") + 1]
            if account == "personal":
                return json.dumps(
                    [
                        _envelope("personal", actionable=True, subject="Invoice"),
                        _envelope("personal", actionable=False, subject="FYI"),
                    ]
                )
            return json.dumps([_envelope("professional", actionable=True, subject="Permit")])
        return json.dumps({"text": "hello"})

    monkeypatch.setattr(mailtool, "run_himalaya", fake_himalaya)
    payload = mailtool.cmd_check(profile, days=2, mailbox="both")
    needs = payload["needs_reply"]
    assert [row["n"] for row in needs] == [1, 2]
    assert needs[0]["mailbox"] == "personal"
    assert needs[0]["subject"] == "Invoice"
    assert needs[1]["mailbox"] == "professional"
    numbered = [m for m in payload["messages"] if m.get("n")]
    assert {m["n"] for m in numbered} == {1, 2}
    last = json.loads(
        (profile / "workspace" / "email" / "last-check.json").read_text(encoding="utf-8")
    )
    assert last["count"] == 2
    assert last["needs_reply"][0]["n"] == 1


def test_match_draft_by_message_id():
    envelopes = [
        {
            "id": "1",
            "message_id": "<a@x>",
            "to": "ada@example.com",
            "subject": "Hello",
        },
        {
            "id": "2",
            "message_id": "<b@x>",
            "to": "ada@example.com",
            "subject": "Hello",
        },
    ]
    matched = match_draft_envelopes(
        envelopes,
        message_id="<b@x>",
        to_addr="ada@example.com",
        subject="Hello",
    )
    assert matched["status"] == "ok"
    assert matched["envelope"]["id"] == "2"


def test_match_draft_falls_back_to_to_and_subject():
    envelopes = [
        {
            "id": "9",
            "message_id": "<changed@example.com>",
            "to": "ada@example.com",
            "subject": "Re: Hello",
        }
    ]
    matched = match_draft_envelopes(
        envelopes,
        message_id="<original@x>",
        to_addr="ada@example.com",
        subject="Hello",
    )
    assert matched["status"] == "ok"
    assert matched["envelope"]["id"] == "9"


def test_match_draft_ambiguous_to_subject():
    envelopes = [
        {
            "id": "1",
            "message_id": "<a@x>",
            "to": "ada@example.com",
            "subject": "Hello",
        },
        {
            "id": "2",
            "message_id": "<b@x>",
            "to": "Ada <ada@example.com>",
            "subject": "Re: Hello",
        },
    ]
    matched = match_draft_envelopes(
        envelopes,
        message_id="<missing@x>",
        to_addr="ada@example.com",
        subject="Hello",
    )
    assert matched["status"] == "ambiguous"
    assert len(matched["candidates"]) == 2


def test_draft_store_roundtrip(tmp_path):
    path = tmp_path / "drafts.json"
    store = DraftStore(path)
    row = store.add(
        mailbox="personal",
        to_addr="ada@example.com",
        subject="Hello",
        message_id="<id@x>",
    )
    assert row["state"] == "drafted"
    assert store.get(row["id"])["to"] == "ada@example.com"
    updated = store.update(row["id"], state="ready")
    assert updated["state"] == "ready"
    assert store.latest()["id"] == row["id"]
