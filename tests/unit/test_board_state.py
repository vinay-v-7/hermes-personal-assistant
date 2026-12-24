"""/api/state carries the people, zone and demo flag the board front end needs."""

from pathlib import Path

from lib import board_actions, settings
from tests.unit.conftest import settings_text


def profile_dir(tmp_path: Path) -> Path:
    home = tmp_path / "hermes" / "profiles" / "person1"
    home.mkdir(parents=True)
    return home


def test_state_lists_two_people_zone_and_user(tmp_path):
    state = board_actions.get_state(profile_dir(tmp_path))
    assert state["me"] == "person1"
    assert state["people"] == [
        {"slug": "person1", "name": "Alex"},
        {"slug": "person2", "name": "Sam"},
    ]
    assert state["timezone"] == "America/New_York"
    assert state["demo"] is False


def test_state_lists_one_person_when_settings_has_one(tmp_path, _assistant_settings):
    text = settings_text()
    start = text.index('[[people]]\nslug = "person2"')
    _assistant_settings.write_text(text[:start], encoding="utf-8")
    settings._cache = None
    state = board_actions.get_state(profile_dir(tmp_path))
    assert [p["slug"] for p in state["people"]] == ["person1"]


def test_demo_flag_follows_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSISTANT_DEMO", "1")
    assert board_actions.get_state(profile_dir(tmp_path))["demo"] is True
