import pytest

from lib.overflow_core import (
    OverflowError,
    claude_argv,
    cursor_argv,
    guard_args,
    guard_argv_length,
    new_job,
    reject_command_flags,
)
import overflow


def test_rejects_force_yolo_and_skip_permissions():
    for flag in ("--force", "--yolo", "--dangerously-skip-permissions"):
        with pytest.raises(OverflowError, match="forbidden"):
            guard_args(["submit", "--tool", "claude", flag])


def test_rejects_unknown_flag():
    with pytest.raises(OverflowError, match="unknown"):
        guard_args(["submit", "--profile", "person2"])


def test_accepts_known_submit_shape():
    guard_args(["submit", "--tool", "claude", "--prompt-file", "p.txt"])
    guard_args(["submit", "--tool", "claude", "--prompt-file", "p.txt", "--kind", "research", "--followup", "next?"])
    guard_args(["submit", "--tool", "claude", "--prompt-file", "p.txt", "--kind", "email-draft", "--meta-file", "m.json"])


def test_writing_kinds_reject_cursor(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    with pytest.raises(OverflowError, match="writing kinds require"):
        new_job(profile="person2", tool="cursor", prompt="x", kind="essay", workspace=str(tmp_path))


def test_built_claude_command_has_no_write_flags(monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    argv = claude_argv()
    reject_command_flags(argv)
    assert "--dangerously-skip-permissions" not in argv
    assert "dontAsk" in argv
    assert "Edit,Write,Bash" in argv
    assert "WebSearch" in argv
    assert "WebFetch" in argv
    assert "summarize this" not in argv


def test_argv_length_guard_for_cmd(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", str(tmp_path / "agent.cmd"))
    (tmp_path / "agent.cmd").write_text("@echo off\n", encoding="utf-8")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    long_prompt = "x" * 9000
    argv = cursor_argv(long_prompt, workspace)
    with pytest.raises(OverflowError, match="command line too long"):
        guard_argv_length(argv)


def test_run_argv_passes_stdin(monkeypatch, tmp_path):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    seen = {}

    def fake_run(argv, cwd, capture_output, text, timeout, check, input=None):
        class R:
            returncode = 0
            stdout = "ok"
            stderr = ""

        seen["input"] = input
        seen["argv"] = list(argv)
        return R()

    monkeypatch.setattr(overflow.subprocess, "run", fake_run)
    out = overflow.run_argv(
        claude_argv(),
        tmp_path,
        10,
        "claude",
        stdin_text="prompt via stdin",
    )
    assert out == "ok"
    assert seen["input"] == "prompt via stdin"
    assert "prompt via stdin" not in seen["argv"]
