from pathlib import Path

import pytest

from lib.overflow_core import (
    OverflowError,
    claude_argv,
    cursor_argv,
    guard_args,
    new_job,
    reject_command_flags,
    scrape_argv,
    unslop_dir,
)
import overflow


def test_scrape_argv_exact(monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.setenv("OVERFLOW_SCRAPE_MODEL", "claude-haiku-5-5")
    argv = scrape_argv()
    reject_command_flags(argv)
    assert argv == [
        "/fake/claude.exe",
        "-p",
        "--model",
        "claude-haiku-5-5",
        "--permission-mode",
        "dontAsk",
        "--tools",
        "Read,Grep,Glob,WebSearch,WebFetch,Bash,Skill",
        "--allowedTools",
        "WebSearch",
        "WebFetch",
        "Bash(scrapling extract:*)",
        "Bash(agent-reach:*)",
        "Bash(curl -s https://r.jina.ai/*)",
        "Bash(yt-dlp --dump-json:*)",
        "Bash(yt-dlp -j:*)",
        "--disallowedTools",
        "Edit,Write,NotebookEdit",
        "--max-turns",
        "40",
        "--output-format",
        "text",
    ]
    assert "find articles" not in argv


def test_claude_and_scrape_preapprove_web_tools(monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    for argv in (claude_argv(), scrape_argv()):
        assert "WebSearch" in argv
        assert "WebFetch" in argv
        allowed_idx = argv.index("--allowedTools")
        allowed = []
        for item in argv[allowed_idx + 1 :]:
            if item.startswith("--"):
                break
            allowed.append(item)
        assert "WebSearch" in allowed
        assert "WebFetch" in allowed
        assert "Edit" not in allowed
        assert "Write" not in allowed
        disallowed = argv[argv.index("--disallowedTools") + 1]
        assert "Edit" in disallowed
        assert "Write" in disallowed


def test_build_command_passes_prompt_via_stdin(monkeypatch, tmp_path):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    argv, stdin_text = overflow.build_command(
        {"tool": "claude", "prompt": "long research prompt", "lane": "ask"}
    )
    assert stdin_text == "long research prompt"
    assert "long research prompt" not in argv
    argv_s, stdin_s = overflow.build_command(
        {"tool": "claude", "prompt": "digest scrape", "lane": "scrape", "model": None}
    )
    assert stdin_s == "digest scrape"
    assert "digest scrape" not in argv_s


def test_cursor_argv_ask_mode_and_model(monkeypatch, tmp_path):
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "/fake/agent.exe")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    argv = cursor_argv("polish this", workspace, model="claude-opus-4-8-medium")
    reject_command_flags(argv)
    assert "--mode=ask" in argv
    assert "--model" in argv
    assert "claude-opus-4-8-medium" in argv
    assert "--force" not in argv
    assert "--yolo" not in argv
    assert "--dangerously-skip-permissions" not in argv


def test_unslop_dir_requires_skill_md(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("UNSLOP_SKILL_DIR", str(empty))
    with pytest.raises(OverflowError, match="SKILL.md"):
        unslop_dir()
    skill = empty / "SKILL.md"
    skill.write_text("# Unslop\n", encoding="utf-8")
    assert unslop_dir() == empty.resolve()


def test_cli_refuses_lane_flag():
    with pytest.raises(OverflowError, match="unknown"):
        guard_args(["submit", "--tool", "claude", "--prompt-file", "p.txt", "--lane", "scrape"])


def test_cli_accepts_kind_and_followup():
    guard_args(
        [
            "submit",
            "--tool",
            "claude",
            "--prompt-file",
            "p.txt",
            "--kind",
            "research",
            "--followup",
            "Shall I draft this?",
        ]
    )


def test_new_job_can_create_scrape_lane(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    job = new_job(
        profile="person1",
        tool="claude",
        prompt="digest",
        lane="scrape",
        deliver_mode="hold",
    )
    assert job["lane"] == "scrape"
    assert job["deliver_mode"] == "hold"


def test_deliver_uses_job_profile_not_script_path(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    sent = []
    for name, token in (("person1", "token-sam"), ("person2", "token-alex")):
        env = home / "profiles" / name / ".env"
        env.parent.mkdir(parents=True)
        env.write_text(
            f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_HOME_CHANNEL={name}-chat\n",
            encoding="utf-8",
        )
    monkeypatch.setattr(
        overflow,
        "telegram_send",
        lambda token, chat, text, parse_mode=None: sent.append((token, chat, text)),
    )
    job = {"id": "abc123", "profile": "person2", "tool": "claude"}
    overflow.deliver(job, "hello from overflow")
    assert sent
    assert sent[0][0] == "token-alex"
    assert sent[0][1] == "person2-chat"
    assert "hello from overflow" in sent[0][2]


def test_long_result_saves_document_and_sends_it(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t1\nTELEGRAM_HOME_CHANNEL=c1\n",
        encoding="utf-8",
    )
    sent = []
    docs = []

    def fake_send(token, chat, text, parse_mode=None):
        sent.append(text)

    def fake_doc(token, chat, path, caption="", mime="text/markdown"):
        docs.append(Path(path))

    monkeypatch.setattr(overflow, "telegram_send", fake_send)
    monkeypatch.setattr(overflow, "telegram_send_document", fake_doc)
    import docdesk

    monkeypatch.setattr(docdesk, "telegram_send", fake_send)
    monkeypatch.setattr(docdesk, "telegram_send_document", fake_doc)
    monkeypatch.setattr(overflow, "write_job", lambda job: None)
    text = "First paragraph.\n\n" + ("x" * 3600)
    job = {"id": "longjob1", "profile": "person1", "tool": "claude", "kind": "research"}
    overflow.deliver(job, text)
    research = profile / "workspace" / "research"
    saved = list(research.glob("*-research-longjob1.md"))
    assert saved
    assert saved[0].read_text(encoding="utf-8").startswith("First paragraph.")
    assert (research / "LAST.md").is_file()
    assert sent
    assert sent[0].startswith("First paragraph.")
    assert docs
    assert any((profile / "workspace" / "docs").iterdir())


def test_hold_mode_does_not_send(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t1\nTELEGRAM_HOME_CHANNEL=c1\n",
        encoding="utf-8",
    )
    sent = []
    monkeypatch.setattr(
        overflow,
        "telegram_send",
        lambda token, chat, text, parse_mode=None: sent.append(text),
    )
    job = {
        "id": "hold1",
        "profile": "person1",
        "tool": "claude",
        "deliver_mode": "hold",
        "kind": "research",
    }
    overflow.deliver(job, "secret digest json" + ("x" * 4000))
    assert sent == []
    assert list((profile / "workspace" / "research").glob("*.md")) == []


def test_short_research_is_saved(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t1\nTELEGRAM_HOME_CHANNEL=c1\n",
        encoding="utf-8",
    )
    sent = []
    docs = []

    def fake_send(token, chat, text, parse_mode=None):
        sent.append(text)

    def fake_doc(token, chat, path, caption="", mime="text/markdown"):
        docs.append(Path(path))

    monkeypatch.setattr(overflow, "telegram_send", fake_send)
    monkeypatch.setattr(overflow, "telegram_send_document", fake_doc)
    import docdesk

    monkeypatch.setattr(docdesk, "telegram_send", fake_send)
    monkeypatch.setattr(docdesk, "telegram_send_document", fake_doc)
    monkeypatch.setattr(overflow, "write_job", lambda job: None)
    job = {"id": "short1", "profile": "person1", "tool": "claude", "kind": "research"}
    overflow.deliver(job, "Short note with sources.")
    path = profile / "workspace" / "research" / "LAST.md"
    assert path.read_text(encoding="utf-8") == "Short note with sources."
    assert sent[0] == "Short note with sources."
    assert docs
    assert any("show it" in s.lower() or "doc " in s.lower() for s in sent)


def test_research_chain_enqueues_one_writing_job(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=t2\nTELEGRAM_HOME_CHANNEL=c2\n",
        encoding="utf-8",
    )
    prompts = Path(__file__).resolve().parents[2] / "scripts" / "runtime" / "prompts"
    assert (prompts / "article.md").is_file()
    created = []
    monkeypatch.setattr(overflow, "write_job", lambda job: None)
    monkeypatch.setattr(overflow, "spawn_worker", lambda: None)
    real_new = overflow.new_job

    def capture_new(**kwargs):
        job = real_new(**kwargs)
        created.append(job)
        return job

    monkeypatch.setattr(overflow, "new_job", capture_new)

    def fake_send(token, chat, text, parse_mode=None):
        return None

    def fake_doc(token, chat, path, caption="", mime="text/markdown"):
        return None

    monkeypatch.setattr(overflow, "telegram_send", fake_send)
    monkeypatch.setattr(overflow, "telegram_send_document", fake_doc)
    import docdesk

    monkeypatch.setattr(docdesk, "telegram_send", fake_send)
    monkeypatch.setattr(docdesk, "telegram_send_document", fake_doc)
    job = {
        "id": "chain1",
        "profile": "person2",
        "tool": "claude",
        "kind": "research",
        "state": "done",
        "meta": {
            "then": {
                "kind": "article",
                "format": "medium",
                "topic": "AI evals",
                "angle": "ship gates",
            }
        },
    }
    overflow.deliver(job, "Research body about evals.")
    assert len(created) == 1
    assert created[0]["kind"] == "article"
    assert created[0]["meta"]["format"] == "medium"
    assert "Research body" in created[0]["prompt"]
