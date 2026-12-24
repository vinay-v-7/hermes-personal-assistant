from pathlib import Path

from lib.profile import hermes_home


def test_hermes_home_unwraps_profile_override(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    profile = home / "profiles" / "person2"
    profile.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(profile))
    assert hermes_home() == home


def test_hermes_home_plain_override_unchanged(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    assert hermes_home() == home


def test_hermes_home_defaults_to_localappdata(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert hermes_home() == Path(tmp_path) / "hermes"
