import json
from datetime import datetime, timedelta, timezone

import pytest

import mailtool
from lib.mail import mark_untrusted

from lib.clock import now_local

# A made-up 16-letter value, built here so the scan never sees a literal password.
PW = "abcd" * 4


def _profile(tmp_path, env_text: str):
    profile = tmp_path / "profiles" / "person1"
    profile.mkdir(parents=True)
    (profile / ".env").write_text(env_text, encoding="utf-8")
    return profile


BOTH_ENV = f"""
GMAIL_ADDRESS=me@example.com
GMAIL_APP_PASSWORD={PW}
GMAIL_PROFESSIONAL_ADDRESS=work@example.com
GMAIL_PROFESSIONAL_APP_PASSWORD={PW}
"""

PERSONAL_ONLY_ENV = f"""
GMAIL_ADDRESS=me@example.com
GMAIL_APP_PASSWORD={PW}
"""


def _envelope(account: str, *, actionable: bool = True) -> dict:
    flags = ["unseen"] if actionable else ["seen"]
    return {
        "id": "11" if account == "personal" else "22",
        "message_id": f"<{account}@mail.example.com>",
        "from": f"{account}@example.com",
        "subject": f"{account} subject",
        "date": datetime.now(timezone.utc).isoformat(),
        "flags": flags,
    }


def test_mark_untrusted_tags_mailbox():
    row = mark_untrusted(_envelope("personal"), mailbox="professional")
    assert row["mailbox"] == "professional"
    assert row["actionable"] is True


def test_check_tags_mailbox_and_upserts_tasks(monkeypatch, tmp_path):
    profile = _profile(tmp_path, BOTH_ENV)

    def fake_himalaya(profile_dir, args, stdin=None):
        if args[0] == "envelope":
            account = args[args.index("-a") + 1]
            return json.dumps([_envelope(account)])
        return json.dumps({"text": "hello"})

    monkeypatch.setattr(mailtool, "run_himalaya", fake_himalaya)
    payload = mailtool.cmd_check(profile, days=2, mailbox="both")
    assert payload["mailboxes"] == ["personal", "professional"]
    assert {row["mailbox"] for row in payload["messages"]} == {
        "personal",
        "professional",
    }
    assert payload["tasks_created"] == 2
    assert payload["warnings"] == []
    tasks_path = profile / "workspace" / "tasks.json"
    stored = json.loads(tasks_path.read_text(encoding="utf-8"))
    assert len(stored["tasks"]) == 2


def test_check_skips_missing_professional(monkeypatch, tmp_path):
    profile = _profile(tmp_path, PERSONAL_ONLY_ENV)

    def fake_himalaya(profile_dir, args, stdin=None):
        account = args[args.index("-a") + 1]
        assert account == "personal"
        if args[0] == "envelope":
            return json.dumps([_envelope("personal", actionable=False)])
        return json.dumps({"text": "fyi"})

    monkeypatch.setattr(mailtool, "run_himalaya", fake_himalaya)
    payload = mailtool.cmd_check(profile, days=2, mailbox="both")
    assert payload["mailboxes"] == ["personal"]
    assert payload["warnings"] == []  # "both" means the configured mailboxes only
    assert payload["tasks_created"] == 0


def test_check_fyi_does_not_create_task(monkeypatch, tmp_path):
    profile = _profile(tmp_path, PERSONAL_ONLY_ENV)

    def fake_himalaya(profile_dir, args, stdin=None):
        if args[0] == "envelope":
            return json.dumps([_envelope("personal", actionable=False)])
        return "{}"

    monkeypatch.setattr(mailtool, "run_himalaya", fake_himalaya)
    payload = mailtool.cmd_check(profile, days=2, mailbox="personal")
    assert payload["count"] == 1
    assert payload["tasks"] == []


def test_draft_requires_mailbox_when_both_exist(tmp_path):
    profile = _profile(tmp_path, BOTH_ENV)
    with pytest.raises(SystemExit):
        mailtool.cmd_draft(
            profile,
            to_addr="ada@example.com",
            subject="Hi",
            body="x",
            in_reply_to=None,
            references=None,
            mailbox=None,
        )


def test_draft_saves_to_gmail_and_store(tmp_path, monkeypatch):
    profile = _profile(tmp_path, BOTH_ENV)
    seen = {}

    def fake_himalaya(profile_dir, args, stdin=None):
        seen["args"] = args
        seen["stdin"] = stdin
        return "{}"

    monkeypatch.setattr(mailtool, "run_himalaya", fake_himalaya)
    payload = mailtool.cmd_draft(
        profile,
        to_addr="ada@example.com",
        subject="Hello",
        body="Hello Ada,\n\nThanks.\n",
        in_reply_to="<id@x>",
        references="<id@x>",
        mailbox="personal",
    )
    assert payload["to"] == "ada@example.com"
    assert payload["mailbox"] == "personal"
    assert payload["sent"] is False
    assert b"Hello Ada" in seen["stdin"]
    assert "[Gmail]/Drafts" in seen["args"]
    listed = mailtool.cmd_drafts(profile)
    assert len(listed["drafts"]) == 1
    assert listed["drafts"][0]["to"] == "ada@example.com"


def test_check_rejects_bad_app_password_without_himalaya(monkeypatch, tmp_path, capsys):
    profile = _profile(
        tmp_path,
        """
GMAIL_ADDRESS=me@example.com
GMAIL_APP_PASSWORD=not an app password
""",
    )

    def boom(*args, **kwargs):
        raise AssertionError("himalaya should not run")

    monkeypatch.setattr(mailtool, "run_himalaya", boom)
    with pytest.raises(SystemExit) as exc:
        mailtool.cmd_check(profile, days=2, mailbox="personal")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "16-letter Google app password" in err
    assert "not an app password" not in err


def test_run_himalaya_surfaces_stdout_json_error(monkeypatch, tmp_path, capsys):
    profile = tmp_path / "profiles" / "person1"
    profile.mkdir(parents=True)
    (profile / ".env").write_text("", encoding="utf-8")

    class Result:
        returncode = 1
        stderr = b""
        stdout = (
            b'{"error":"Account `personal` not found, the configuration holds: person2",'
            b'"sources":[],"backtrace":null}'
        )

    monkeypatch.setattr(mailtool, "himalaya_bin", lambda: "himalaya")
    monkeypatch.setattr(mailtool.subprocess, "run", lambda *a, **k: Result())
    with pytest.raises(SystemExit) as exc:
        mailtool.run_himalaya(profile, ["envelope", "list", "-a", "personal"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "Account `personal` not found" in err
    assert "person2" in err


def test_himalaya_error_text_prefers_json_error_field():
    text = mailtool.himalaya_error_text(
        '{"error":"Account `personal` not found"}',
        "",
    )
    assert text == "Account `personal` not found"


def test_followup_add_writes_task(tmp_path):
    due_day = (now_local() + timedelta(days=7)).date().isoformat()
    profile = _profile(tmp_path, BOTH_ENV)
    payload = mailtool.cmd_followup_add(
        profile,
        message_id="<thread@mail.example.com>",
        subject="Permit",
        counterpart="ada@example.com",
        due=due_day,
        mailbox="professional",
    )
    assert payload["followup"]["mailbox"] == "professional"
    assert payload["task"]["mailbox"] == "professional"
    assert payload["task"]["due"] == due_day
