"""Overflow settings: helper gate, model names, polish argv. No real tool is started."""

import argparse
from pathlib import Path

import pytest

import overflow
from lib import settings
from lib.overflow_core import (
    FORBIDDEN_FLAGS,
    OverflowError,
    claude_argv,
    claude_polish_argv,
    helper_on,
    model_for,
    polish_tool,
    reject_command_flags,
    scrape_argv,
)
from lib.settings import SettingsError


def add_overflow(body: str) -> None:
    path = Path(__import__("os").environ["ASSISTANT_SETTINGS"])
    path.write_text(path.read_text(encoding="utf-8") + "\n[overflow]\n" + body, encoding="utf-8")
    settings._cache = None


def test_defaults_are_off_and_no_model_flag(monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    for name in ("OVERFLOW_WRITE_MODEL", "OVERFLOW_SCRAPE_MODEL", "OVERFLOW_UNSLOP_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert helper_on() is False
    assert polish_tool() == "none"
    assert "--model" not in claude_argv()
    assert "--model" not in scrape_argv()


def test_no_helper_refuses_submit_and_starts_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(overflow, "spawn_worker", lambda: pytest.fail("worker must not start"))
    args = argparse.Namespace(
        prompt_file=str(tmp_path / "p.txt"), kind=None, tool="claude",
        workspace=None, followup=None, meta_file=None,
    )
    with pytest.raises(SystemExit):
        overflow.cmd_submit("person1", args)
    err = capsys.readouterr().err
    assert "not set up yet" in err


def test_helper_claude_turns_it_on(_assistant_settings):
    add_overflow('helper = "claude"\npolish = "claude"\n')
    assert helper_on() is True
    assert polish_tool() == "claude"


def test_env_model_beats_settings(_assistant_settings, monkeypatch):
    add_overflow('write_model = "claude-sonnet-5-6"\n')
    monkeypatch.setenv("OVERFLOW_WRITE_MODEL", "claude-opus-5-6")
    assert model_for("write") == "claude-opus-5-6"
    monkeypatch.delenv("OVERFLOW_WRITE_MODEL")
    assert model_for("write") == "claude-sonnet-5-6"


def test_claude_argv_adds_model_flag_as_one_argv_pair(_assistant_settings, monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    add_overflow('write_model = "claude-sonnet-5-6"\n')
    argv = claude_argv()
    reject_command_flags(argv)
    i = argv.index("--model")
    assert argv[i + 1] == "claude-sonnet-5-6"


def test_collect_model_from_settings_reaches_scrape_argv(_assistant_settings, monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.delenv("OVERFLOW_SCRAPE_MODEL", raising=False)
    add_overflow('collect_model = "claude-haiku-5-5"\n')
    argv = scrape_argv()
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"


@pytest.mark.parametrize("bad", ["--yolo", "--force", "-x", "a b", "x" * 101])
def test_bad_model_name_in_settings_is_refused(_assistant_settings, bad):
    add_overflow(f'collect_model = "{bad}"\n')
    with pytest.raises(SettingsError, match="overflow.collect_model"):
        settings.load()


def test_bad_model_name_in_environment_is_refused(monkeypatch):
    monkeypatch.setenv("OVERFLOW_UNSLOP_MODEL", "--dangerously-skip-permissions")
    with pytest.raises(OverflowError, match="bad model name for polish"):
        model_for("polish")


def test_bad_polish_and_helper_values_are_refused(_assistant_settings):
    add_overflow('polish = "gpt"\n')
    with pytest.raises(SettingsError, match="overflow.polish"):
        settings.load()


def test_providers_must_be_a_list_of_names(_assistant_settings):
    _assistant_settings.write_text(
        _assistant_settings.read_text(encoding="utf-8") + '\n[brain]\nproviders = "openrouter"\n',
        encoding="utf-8",
    )
    settings._cache = None
    with pytest.raises(SettingsError, match="brain.providers"):
        settings.load()


def test_claude_polish_argv_is_read_only_and_has_no_forbidden_flags(monkeypatch):
    monkeypatch.setenv("OVERFLOW_CLAUDE_BIN", "/fake/claude.exe")
    monkeypatch.delenv("OVERFLOW_UNSLOP_MODEL", raising=False)
    argv = claude_polish_argv("claude-sonnet-5-6")
    reject_command_flags(argv)
    for flag in FORBIDDEN_FLAGS:
        assert flag not in argv
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
    disallowed = argv[argv.index("--disallowedTools") + 1]
    for tool in ("Edit", "Write", "Bash", "WebFetch", "WebSearch"):
        assert tool in disallowed
    assert argv[argv.index("--model") + 1] == "claude-sonnet-5-6"
    assert "--model" not in claude_polish_argv()


def test_forbidden_flag_is_still_refused():
    with pytest.raises(OverflowError, match="forbidden flag"):
        reject_command_flags(["/fake/claude.exe", "--yolo"])


def test_example_settings_file_passes_the_real_check():
    import tomllib

    root = Path(__file__).resolve().parents[2]
    data = tomllib.loads((root / "assistant.example.toml").read_text(encoding="utf-8"))
    settings.check(data)
    assert data["overflow"]["helper"] == "claude"
