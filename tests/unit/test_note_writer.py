"""Note writers: how each tool is started, what it may see, and the real `overflow.py compact`
command with a stand-in writer program. No real AI tool runs here."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lib import note_writer, overflow_core, settings
from lib.overflow_core import FORBIDDEN_FLAGS, OverflowError

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def fake_programs(monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "claude")
    monkeypatch.setenv("OVERFLOW_CURSOR_BIN", "agent")
    monkeypatch.setenv("NOTE_ANTIGRAVITY_BIN", "agy")
    monkeypatch.setattr(note_writer.shutil, "which", lambda name: f"/fake/{name}")


class Runner:
    def __init__(self, out="Goal: a note", code=0, error=None):
        self.out, self.code, self.error = out, code, error

    def __call__(self, argv, **kwargs):
        self.argv, self.kwargs = argv, kwargs
        self.files = {p.name: p.read_text(encoding="utf-8") for p in Path(kwargs["cwd"]).iterdir()}
        if self.error:
            raise self.error
        return SimpleNamespace(returncode=self.code, stdout=self.out, stderr="")


def test_claude_gets_no_tools_no_mcp_and_the_prompt_on_stdin():
    runner = Runner()
    assert note_writer.write("claude", "claude-haiku-5-5", "THE CHAT", runner=runner) == "Goal: a note"
    argv = runner.argv
    assert argv[argv.index("--tools") + 1] == ""
    for flag in ("--strict-mcp-config", "--safe-mode", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    assert runner.kwargs["input"] == "THE CHAT" and runner.files == {}


def test_cursor_and_antigravity_read_a_file_in_their_most_careful_mode():
    runner = Runner()
    note_writer.write("cursor", "auto", "THE CHAT", runner=runner)
    assert "--mode=ask" in runner.argv and runner.files == {note_writer.INPUT_FILE: "THE CHAT"}
    note_writer.write("antigravity", "some-model", "THE CHAT", runner=runner)
    assert runner.argv[0] == "agy" and "--sandbox" in runner.argv
    assert runner.argv[runner.argv.index("--mode") + 1] == "plan"
    assert runner.argv[runner.argv.index("--model") + 1] == "some-model"
    assert runner.files == {note_writer.INPUT_FILE: "THE CHAT"}
    assert not any("THE CHAT" in arg for arg in runner.argv)


def test_custom_command_fills_in_its_places_or_uses_stdin():
    runner = Runner()
    note_writer.write("command", "m-1", "THE CHAT", ["tool", "--ask", "{input_file}", "--model={model}"], runner)
    assert runner.argv[0] == "/fake/tool" and runner.argv[2].endswith(note_writer.INPUT_FILE)
    assert runner.argv[3] == "--model=m-1" and "input" not in runner.kwargs
    note_writer.write("command", "", "THE CHAT", ["tool", "-p"], runner)
    assert runner.kwargs["input"] == "THE CHAT" and runner.argv == ["/fake/tool", "-p"]


@pytest.mark.parametrize("flag", FORBIDDEN_FLAGS)
def test_a_custom_command_cannot_skip_permission_checks(flag):
    runner = Runner()
    assert note_writer.write("command", "", "x", ["tool", flag], runner) is None
    assert not hasattr(runner, "argv"), "it must not be started"


def test_the_two_lists_of_unsafe_flags_are_the_same():
    assert set(settings.UNSAFE_FLAGS) == set(FORBIDDEN_FLAGS)


def test_no_shell_a_throwaway_folder_and_no_bot_or_mail_secrets(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "fake")
    runner = Runner()
    note_writer.write("claude", "", "x", runner=runner)
    assert "shell" not in runner.kwargs and not Path(runner.kwargs["cwd"]).exists()
    assert not [k for k in runner.kwargs["env"] if k.upper().startswith(("TELEGRAM_", "GMAIL_"))]


@pytest.mark.parametrize("runner", [
    Runner(code=1), Runner(out="  "), Runner(error=OSError("gone")),
    Runner(error=subprocess.TimeoutExpired("claude", 1)),
])
def test_a_failed_writer_returns_nothing(runner):
    assert note_writer.write("claude", "", "x", runner=runner) is None


def test_unknown_writer_is_refused(tmp_path):
    with pytest.raises(OverflowError, match="unknown note writer"):
        note_writer.build("model", "", "x", tmp_path, [])


# ---------- overflow.py ----------

@pytest.fixture
def installed(tmp_path, _assistant_settings, monkeypatch):
    """A profile with the real scripts, and a stand-in for claude that echoes a fixed note."""
    monkeypatch.undo()  # this part runs a real child process
    home = tmp_path / "hermes" / "profiles" / "person2"
    shutil.copytree(REPO / "scripts" / "runtime", home / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    (home / "workspace" / "conversations").mkdir(parents=True)
    if os.name == "nt":
        stub = tmp_path / "claude.cmd"
        stub.write_text("@echo Goal: stub note\r\n", encoding="ascii")
    else:
        stub = tmp_path / "claude"
        stub.write_text("#!/bin/sh\necho 'Goal: stub note'\n", encoding="ascii")
        stub.chmod(0o755)
    text = _assistant_settings.read_text(encoding="utf-8")
    _assistant_settings.write_text(text + '\n[context_keeper]\nenabled = true\nwriter = "claude"\n', encoding="utf-8")
    env = {**os.environ, "OVERFLOW_CLAUDE_BIN": str(stub), "HERMES_HOME": str(tmp_path / "hermes"),
           "ASSISTANT_SETTINGS": str(_assistant_settings)}

    def call(*args):
        return subprocess.run([sys.executable, str(home / "scripts" / "overflow.py"), *args],
                              capture_output=True, text=True, env=env, check=False)

    return home, call, _assistant_settings


def test_compact_runs_the_chosen_writer_and_refuses_everything_else(installed):
    home, call, settings_file = installed
    payload = {"writer": "claude", "title": "--force \U0001F642", "max_tokens": 800,
               "messages": [{"role": "user", "content": f"point {i} \U0001F642"} for i in range(4)]}
    inside = home / "workspace" / "conversations" / "in.json"
    inside.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    done = call("compact", "--input-file", str(inside))
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["via"] == "claude" and "Goal: stub note" in result["capsule"]

    outside = home.parent / "other.json"
    outside.write_text(json.dumps(payload), encoding="utf-8")
    refused = call("compact", "--input-file", str(outside))
    assert refused.returncode != 0 and "inside workspace/conversations" in refused.stderr

    inside.write_text(json.dumps({**payload, "writer": "cursor"}), encoding="utf-8")
    assert "not turned on" in call("compact", "--input-file", str(inside)).stderr

    inside.write_text(json.dumps(payload), encoding="utf-8")
    settings_file.write_text(settings_file.read_text(encoding="utf-8").replace("enabled = true", "enabled = false"), encoding="utf-8")
    assert "not turned on" in call("compact", "--input-file", str(inside)).stderr


def test_brief_status_leaves_out_the_prompt():
    job = {"id": "j1", "kind": "article", "state": "done", "prompt": "private words", "followup": "x", "meta": {"a": 1}}
    brief = overflow_core.brief_job(job)
    assert brief["id"] == "j1" and "prompt" not in brief and "private words" not in json.dumps(brief)
    overflow_core.guard_args(["status", "--brief"])
    overflow_core.guard_args(["compact", "--input-file", "x.json"])
