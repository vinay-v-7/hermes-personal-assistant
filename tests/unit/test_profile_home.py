import os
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


def test_hermes_home_default_location_follows_the_system(tmp_path, monkeypatch):
    # Windows: %LOCALAPPDATA%\hermes. Other systems: ~/.hermes. Home is a temp folder here.
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    expected = tmp_path / "local" / "hermes" if os.name == "nt" else tmp_path / ".hermes"
    assert hermes_home() == expected
