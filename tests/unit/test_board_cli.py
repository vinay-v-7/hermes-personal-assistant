"""board.py command line: the demo and help must work with no settings file and never read the live Hermes folder."""

import pytest

import board


@pytest.fixture()
def no_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSISTANT_SETTINGS", str(tmp_path / "missing" / "assistant.toml"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))  # any accidental default path lands here
    return tmp_path


def test_help_works_without_settings(no_settings):
    with pytest.raises(SystemExit) as exc:
        board.main(["--help"])
    assert exc.value.code == 0


def test_shared_help_works_without_settings(no_settings):
    with pytest.raises(SystemExit) as exc:
        board.main(["shared", "add", "--help"])
    assert exc.value.code == 0


def test_demo_starts_without_settings(no_settings, monkeypatch):
    seen = {}

    def fake_demo(people, port):
        seen.update(people=people, port=port)
        return 0

    import lib.board_demo as demo_module
    monkeypatch.setattr(demo_module, "run_demo", fake_demo)
    assert board.main(["demo", "--people", "1", "--port", "8799"]) == 0
    assert seen == {"people": 1, "port": 8799}


def test_unknown_assignee_is_refused_after_parsing(monkeypatch):
    with pytest.raises(SystemExit) as exc:
        board.main(["shared", "add", "--kind", "task", "--title", "x", "--assignee", "nobody"])
    assert exc.value.code == 2
