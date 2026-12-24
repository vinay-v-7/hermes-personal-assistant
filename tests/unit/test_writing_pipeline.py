import json
from pathlib import Path

import pytest

import overflow
from lib import settings
from lib.mail import TaskStore
from lib.overflow_core import argv_length, new_job, write_job


def test_stage2_receives_stage1_draft(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")

    seen = {}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        if "claude" in Path(str(argv[0])).name.lower():
            R.stdout = "DRAFT BODY FROM CLAUDE"
            seen["stage1"] = True
            seen["stage1_stdin"] = input
            return R()
        seen["stage2_prompt"] = argv[-1]
        seen["stage2_cwd"] = Path(cwd)
        seen["stage2_draft"] = (Path(cwd) / "draft.md").read_text(encoding="utf-8")
        seen["stage2_argv_len"] = argv_length(argv)
        R.stdout = "<<<UNSLOP>>>\nPOLISHED BODY\n<<<END>>>"
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="write an essay about tea",
        kind="essay",
    )
    text = overflow.run_writing_pipeline(job)
    assert seen["stage1"] is True
    assert seen["stage1_stdin"] == "write an essay about tea"
    assert "DRAFT BODY FROM CLAUDE" in seen["stage2_draft"]
    assert "DRAFT BODY FROM CLAUDE" not in seen["stage2_prompt"]
    assert "draft.md" in seen["stage2_prompt"]
    assert seen["stage2_cwd"].name.startswith("unslop-")
    assert not seen["stage2_cwd"].exists()
    assert text == "POLISHED BODY"
    assert Path(job["draft_path"]).read_text(encoding="utf-8").startswith("DRAFT BODY")
    assert Path(job["result_path"]).read_text(encoding="utf-8").startswith("POLISHED")


def test_long_unslop_draft_stays_under_cmd_limit(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", str(tmp_path / "agent.cmd"))
    (tmp_path / "agent.cmd").write_text("@echo off\n", encoding="utf-8")

    seen = {}
    long_draft = "D" * 50_000

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        if "claude" in Path(str(argv[0])).name.lower():
            R.stdout = long_draft
            return R()
        seen["argv"] = list(argv)
        seen["argv_len"] = argv_length(argv)
        seen["draft_exists"] = (Path(cwd) / "draft.md").is_file()
        seen["staged"] = Path(cwd)
        R.stdout = "<<<UNSLOP>>>\nshort polished\n<<<END>>>"
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="write a long essay",
        kind="essay",
    )
    text = overflow.run_writing_pipeline(job)
    assert text == "short polished"
    assert seen["draft_exists"] is True
    assert seen["argv_len"] < 8000
    assert long_draft not in "".join(seen["argv"])
    assert not seen["staged"].exists()


def test_marker_extraction():
    assert overflow.extract_unslop("noise\n<<<UNSLOP>>>\nHi\n<<<END>>>\n") == "Hi"
    assert overflow.extract_unslop("no markers") is None


def test_recover_unslop_from_trailing_draft():
    draft = (
        "Title: Example\n\nAuthor voice: first person.\n\n---\n\n"
        "Body of the piece with enough text to pass the length floor.\n"
    )
    raw = "thinking aloud\n\n```text\nBody of the piece with enough text to pass the length floor.\n```\n\n**Report**\n- done\n"
    assert overflow.recover_unslop(raw, draft) == (
        "Body of the piece with enough text to pass the length floor."
    )
    assert overflow.recover_unslop("unrelated", draft) is None


def test_identity_unslop_when_audit_keeps_draft():
    draft = "Title: Example\n\nKept as written with enough body text here.\n"
    raw = "Near-zero rewriting by design. The over-correction guard says a clean page gets few touches."
    assert overflow.identity_unslop(raw, draft) == draft.strip()
    assert overflow.identity_unslop("please rewrite everything heavily", draft) is None


def test_stage2_failure_delivers_labelled_draft(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "first draft"
            stderr = ""

        if "agent" in Path(str(argv[0])).name.lower():
            R.returncode = 1
            R.stdout = "boom"
            return R()
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(profile="person1", tool="claude", prompt="essay brief", kind="essay")
    text = overflow.run_writing_pipeline(job)
    assert text.startswith("unslop pass failed, unpolished draft")
    assert "first draft" in text
    assert job.get("stage2_error")


def test_email_draft_skips_unslop_and_saves_once(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")
    calls = {"save": 0, "replace": 0, "cursor": 0}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        if "claude" in Path(str(argv[0])).name.lower():
            R.stdout = "Dear Ada,"
            return R()
        calls["cursor"] += 1
        R.stdout = "<<<UNSLOP>>>\nshould not run\n<<<END>>>"
        return R()

    def fake_save(profile_dir, **kwargs):
        calls["save"] += 1
        assert kwargs["to_addr"] == "ada@example.com"
        assert kwargs["body"] == "Dear Ada,"
        return {
            "mailbox": "personal",
            "draft": {"id": "d-1"},
            "preview": kwargs["body"],
        }

    def fake_replace(*args, **kwargs):
        calls["replace"] += 1
        return {"status": "ok"}

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    monkeypatch.setattr(overflow, "save_draft", fake_save)
    monkeypatch.setattr(overflow, "replace_draft", fake_replace)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="reply politely",
        kind="email-draft",
        meta={
            "mailbox": "personal",
            "to": "ada@example.com",
            "subject": "Hello",
        },
    )
    text = overflow.run_writing_pipeline(job)
    assert text == "Dear Ada,"
    assert calls["save"] == 1
    assert calls["replace"] == 0
    assert calls["cursor"] == 0
    assert job.get("email_draft_id") == "d-1"
    pending = profile / "workspace" / "drafts" / "pending" / f"{job['id']}.json"
    assert not pending.exists()
    assert "save it" not in overflow.writing_followup(job).lower()


def test_email_draft_with_draft_id_replaces(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    store = overflow.email_draft_store(profile)
    row = store.add(
        mailbox="personal",
        to_addr="ada@example.com",
        subject="Hello",
        message_id="<old@x>",
    )
    calls = {"save": 0, "replace": 0}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "Shorter body"
            stderr = ""

        return R()

    def fake_save(*args, **kwargs):
        calls["save"] += 1
        return {}

    def fake_replace(profile_dir, draft_row, body, **kwargs):
        calls["replace"] += 1
        assert draft_row["id"] == row["id"]
        assert body == "Shorter body"
        return {"status": "ok", "draft": draft_row}

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    monkeypatch.setattr(overflow, "save_draft", fake_save)
    monkeypatch.setattr(overflow, "replace_draft", fake_replace)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="shorten",
        kind="email-draft",
        meta={
            "mailbox": "personal",
            "to": "ada@example.com",
            "subject": "Hello",
            "draft_id": row["id"],
        },
    )
    text = overflow.run_writing_pipeline(job)
    assert text == "Shorter body"
    assert calls["replace"] == 1
    assert calls["save"] == 0


def test_email_unslop_replaces_and_sets_ready(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")
    store = overflow.email_draft_store(profile)
    row = store.add(
        mailbox="personal",
        to_addr="ada@example.com",
        subject="Hello",
        message_id="<draft@x>",
    )
    seen = {"body": None, "state": None}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "<<<UNSLOP>>>\nPolished Ada\n<<<END>>>"
            stderr = ""

        return R()

    def fake_replace(profile_dir, draft_row, body, **kwargs):
        seen["body"] = body
        seen["state"] = kwargs.get("state")
        store.update(draft_row["id"], state=kwargs.get("state") or "ready")
        return {"status": "ok", "draft": store.get(draft_row["id"])}

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    monkeypatch.setattr(overflow, "replace_draft", fake_replace)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="Dear Ada, long version",
        kind="unslop",
        meta={
            "mailbox": "personal",
            "email_draft_id": row["id"],
            "mode": "email",
        },
    )
    text = overflow.run_writing_pipeline(job)
    assert text == "Polished Ada"
    assert seen["body"] == "Polished Ada"
    assert seen["state"] == "ready"
    assert store.get(row["id"])["state"] == "ready"
    assert "ready to send" in overflow.writing_followup(job).lower()


def test_email_unslop_failure_leaves_draft_untouched(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")
    store = overflow.email_draft_store(profile)
    row = store.add(
        mailbox="personal",
        to_addr="ada@example.com",
        subject="Hello",
        message_id="<draft@x>",
    )
    calls = {"replace": 0}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 1
            stdout = "boom"
            stderr = ""

        return R()

    def fake_replace(*args, **kwargs):
        calls["replace"] += 1
        return {"status": "ok"}

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    monkeypatch.setattr(overflow, "replace_draft", fake_replace)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="Dear Ada,",
        kind="unslop",
        meta={
            "mailbox": "personal",
            "email_draft_id": row["id"],
            "mode": "email",
        },
    )
    text = overflow.run_writing_pipeline(job)
    assert text == "Dear Ada,"
    assert calls["replace"] == 0
    assert job.get("email_polish_failed") is True
    assert store.get(row["id"])["state"] == "drafted"
    assert "unchanged" in overflow.writing_followup(job).lower()


def test_format_post_delivered_via_docdesk(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t2\nTELEGRAM_HOME_CHANNEL=c2\n",
        encoding="utf-8",
    )
    sent = []
    docs = []
    monkeypatch.setattr(
        overflow,
        "telegram_send",
        lambda token, chat, text, parse_mode=None: sent.append(text),
    )
    monkeypatch.setattr(
        overflow,
        "telegram_send_document",
        lambda token, chat, path, caption="", mime="text/markdown": docs.append(
            (Path(path), mime, caption)
        ),
    )
    import docdesk

    monkeypatch.setattr(docdesk, "telegram_send", overflow.telegram_send)
    monkeypatch.setattr(docdesk, "telegram_send_document", overflow.telegram_send_document)
    job = {
        "id": "post1",
        "profile": "person2",
        "tool": "claude",
        "kind": "post-draft",
        "meta": {"format": "linkedin-post", "topic": "Cadence"},
        "result_path": str(profile / "workspace" / "writing" / "post1.final.md"),
    }
    Path(job["result_path"]).parent.mkdir(parents=True, exist_ok=True)
    Path(job["result_path"]).write_text("A <hook> & draft\n", encoding="utf-8")
    overflow.deliver(job, "A <hook> & draft")
    assert sent
    assert any("Cadence" in s or "¶" in s or "characters" in s for s in sent)
    assert any(mime == "text/html" for _, mime, _ in docs)
    # Reminder is deferred to finalize.
    tasks = TaskStore(profile / "workspace" / "tasks.json").list()
    assert not any("Post on LinkedIn" in str(t.get("title")) for t in tasks)


def test_format_article_docdesk_delivery(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    writing = profile / "workspace" / "writing"
    writing.mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t2\nTELEGRAM_HOME_CHANNEL=c2\n",
        encoding="utf-8",
    )
    sent = []
    docs = []
    monkeypatch.setattr(
        overflow,
        "telegram_send",
        lambda token, chat, text, parse_mode=None: sent.append(text),
    )
    monkeypatch.setattr(
        overflow,
        "telegram_send_document",
        lambda token, chat, path, caption="", mime="text/markdown": docs.append(
            (Path(path), mime, caption)
        ),
    )
    import docdesk

    monkeypatch.setattr(docdesk, "telegram_send", overflow.telegram_send)
    monkeypatch.setattr(docdesk, "telegram_send_document", overflow.telegram_send_document)
    body = "# Eval gates\n\nSubtitle here.\n\n## Why it matters\n\nFirst paragraph of the piece.\n"
    final = writing / "day-article-art1.final.md"
    final.write_text(body, encoding="utf-8")
    job = {
        "id": "art1",
        "profile": "person2",
        "tool": "claude",
        "kind": "article",
        "meta": {"format": "medium", "topic": "Eval gates"},
        "result_path": str(final),
    }
    overflow.deliver(job, body)
    assert sent
    assert any("Eval gates" in s or "¶" in s for s in sent)
    assert any(mime == "text/html" for _, mime, _ in docs)
    docs_root = profile / "workspace" / "docs"
    assert docs_root.is_dir()
    assert any(docs_root.iterdir())
    tasks = TaskStore(profile / "workspace" / "tasks.json").list()
    assert not any("Post on Medium" in str(t.get("title")) for t in tasks)


def test_revise_and_draft_skip_unslop(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    seen = {"cursor": 0}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "DRAFT ONLY"
            stderr = ""

        if "agent" in Path(str(argv[0])).name.lower():
            seen["cursor"] += 1
            R.stdout = "<<<UNSLOP>>>\nSHOULD NOT\n<<<END>>>"
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    from lib.docdesk_core import register_doc

    meta = register_doc(profile, title="R2", kind="article", text="Old para\n\nTwo\n")
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="revise please",
        kind="revise",
        meta={"doc_id": meta["id"], "base_version": 1},
    )
    text = overflow.run_writing_pipeline(job)
    assert text.strip() == "DRAFT ONLY"
    assert seen["cursor"] == 0

    job2 = new_job(
        profile="person2",
        tool="claude",
        prompt="write post",
        kind="post-draft",
        meta={"format": "linkedin-post", "topic": "T"},
    )
    text2 = overflow.run_writing_pipeline(job2)
    assert text2.strip() == "DRAFT ONLY"
    assert seen["cursor"] == 0


def test_finalize_unslop_only(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    skill = tmp_path / "unslop"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill))
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")
    seen = {"claude": 0, "cursor": 0}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        if "claude" in Path(str(argv[0])).name.lower():
            seen["claude"] += 1
            R.stdout = "should not draft"
        else:
            seen["cursor"] += 1
            seen["draft"] = (Path(cwd) / "draft.md").read_text(encoding="utf-8")
            R.stdout = "<<<UNSLOP>>>\nPOLISHED FINAL\n<<<END>>>"
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(
        profile="person2",
        tool="claude",
        prompt="Draft body here",
        kind="unslop",
        meta={"finalize": True, "doc_id": "x"},
    )
    text = overflow.run_writing_pipeline(job)
    assert text == "POLISHED FINAL"
    assert seen["claude"] == 0
    assert seen["cursor"] == 1
    assert "Draft body here" in seen["draft"]


def _set_polish(value: str) -> None:
    import os

    path = Path(os.environ["ASSISTANT_SETTINGS"])
    path.write_text(path.read_text(encoding="utf-8").replace(
        'polish = "cursor"', f'polish = "{value}"'), encoding="utf-8")
    settings._cache = None


def _unslop_home(tmp_path, monkeypatch, skill_dir=None):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    if skill_dir is None:
        skill_dir = tmp_path / "unslop"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("# Unslop\n", encoding="utf-8")
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(skill_dir))
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")


def test_polish_claude_runs_read_only_with_prompt_on_stdin(tmp_path, monkeypatch):
    _unslop_home(tmp_path, monkeypatch)
    _set_polish("claude")
    seen = {"cursor": 0}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        name = Path(str(argv[0])).name.lower()
        if "agent" in name:
            seen["cursor"] += 1
            R.stdout = "<<<UNSLOP>>>\nWRONG TOOL\n<<<END>>>"
        elif "--tools" in argv and argv[argv.index("--tools") + 1] == "Read,Grep,Glob":
            seen["polish_stdin"] = input
            seen["polish_cwd"] = Path(cwd)
            seen["polish_draft"] = (Path(cwd) / "draft.md").read_text(encoding="utf-8")
            R.stdout = "<<<UNSLOP>>>\nPOLISHED BODY\n<<<END>>>"
        else:
            R.stdout = "DRAFT BODY FROM CLAUDE"
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(profile="person2", tool="claude", prompt="write an essay about tea", kind="essay")
    text = overflow.run_writing_pipeline(job)
    assert seen["cursor"] == 0
    assert "draft.md" in seen["polish_stdin"]
    assert "DRAFT BODY FROM CLAUDE" in seen["polish_draft"]
    assert seen["polish_cwd"].name.startswith("unslop-")
    assert not seen["polish_cwd"].exists()
    assert text == "POLISHED BODY"


def test_polish_none_marks_draft_not_polished(tmp_path, monkeypatch):
    _unslop_home(tmp_path, monkeypatch)
    _set_polish("none")
    calls = []

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "DRAFT BODY FROM CLAUDE"
            stderr = ""

        calls.append(Path(str(argv[0])).name)
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(profile="person2", tool="claude", prompt="write an essay about tea", kind="essay")
    text = overflow.run_writing_pipeline(job)
    assert calls == ["claude.exe"]
    assert text.startswith("not polished")
    assert "DRAFT BODY FROM CLAUDE" in text
    assert job["stage2_error"] == "polish is off"


def test_missing_unslop_skill_returns_draft_with_note(tmp_path, monkeypatch):
    _unslop_home(tmp_path, monkeypatch, skill_dir=tmp_path / "no-such-skill")
    _set_polish("claude")

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "DRAFT BODY FROM CLAUDE"
            stderr = ""

        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    job = new_job(profile="person2", tool="claude", prompt="write an essay about tea", kind="essay")
    text = overflow.run_writing_pipeline(job)
    assert text.startswith("unslop pass failed, unpolished draft")
    assert "DRAFT BODY FROM CLAUDE" in text


@pytest.fixture(autouse=True)
def _overflow_on_with_cursor_polish():
    """Existing tests were written for cursor polish; the helper must be on for them."""
    import os

    path = Path(os.environ["ASSISTANT_SETTINGS"])
    path.write_text(path.read_text(encoding="utf-8") + '\n[overflow]\nhelper = "claude"\npolish = "cursor"\n', encoding="utf-8")
    settings._cache = None
