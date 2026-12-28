"""assistant.toml: missing, broken, one person, two people."""
from __future__ import annotations

import pytest

from lib import settings
from lib.settings import SettingsError
from tests.unit.conftest import settings_text


def reset(path, text):
    path.write_text(text, encoding="utf-8")
    settings._cache = None


def test_loads_two_people(_assistant_settings):
    settings._cache = None
    assert settings.slugs() == ("person1", "person2")
    assert settings.display_name("person1") == "Alex"
    assert settings.other("person1") == "person2"
    assert settings.timezone_for("person2").key == "Europe/Berlin"
    assert settings.feature("email") is False


def test_one_person_has_no_other(_assistant_settings):
    one = settings_text().split("[[people]]")[0] + "[[people]]" + settings_text().split("[[people]]")[1]
    reset(_assistant_settings, one)
    assert settings.slugs() == ("person1",)
    assert settings.other("person1") is None


def test_missing_file_says_what_to_run(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSISTANT_SETTINGS", str(tmp_path / "nope.toml"))
    settings._cache = None
    with pytest.raises(SettingsError, match="Run python setup_assistant.py"):
        settings.load()


def test_broken_toml_names_the_file(_assistant_settings):
    reset(_assistant_settings, "[[people\nslug =")
    with pytest.raises(SettingsError, match="not valid TOML"):
        settings.load()


def test_unknown_zone_names_the_field(_assistant_settings):
    reset(_assistant_settings, settings_text("Mars/Olympus", "Europe/Berlin"))
    with pytest.raises(SettingsError, match=r"people\[0\]\.timezone"):
        settings.load()


def test_wrong_slug_is_refused(_assistant_settings):
    text = settings_text().replace('slug = "person2"', 'slug = "person7"')
    reset(_assistant_settings, text)
    with pytest.raises(SettingsError, match="people\\[1\\]\\.slug"):
        settings.load()


def test_no_people_is_refused(_assistant_settings):
    reset(_assistant_settings, "version = 1\n")
    with pytest.raises(SettingsError, match="one or two entries"):
        settings.load()


def test_unknown_digest_section_is_refused(_assistant_settings):
    text = settings_text().replace(
        'digest_sections = ["articles", "news", "videos", "jobs", "fellowships"]',
        'digest_sections = ["horoscopes"]')
    reset(_assistant_settings, text)
    with pytest.raises(SettingsError, match="unknown values"):
        settings.load()


def test_unknown_person_is_refused(_assistant_settings):
    settings._cache = None
    with pytest.raises(SettingsError, match="no person person9"):
        settings.person("person9")


def test_bad_helper_choice_is_refused(_assistant_settings):
    reset(_assistant_settings, settings_text() + '\n[overflow]\nhelper = "gpt"\n')
    with pytest.raises(SettingsError, match="overflow.helper"):
        settings.load()


# ---------- context keeper ----------

def _keeper(path, body):
    from lib import settings as live

    path.write_text(path.read_text(encoding="utf-8") + "\n[context_keeper]\n" + body, encoding="utf-8")
    live._cache = None
    return live


def test_context_keeper_is_off_without_a_table(_assistant_settings):
    from lib import settings as live

    assert live.context_keeper()["enabled"] is False
    assert live.note_writers() == []


def test_context_keeper_writers_keep_their_order(_assistant_settings):
    live = _keeper(_assistant_settings, 'enabled = true\nwriter = "cursor"\nbackup_writer = "claude"\nbackup_model = "m-1"\n')
    assert live.note_writers() == [("cursor", ""), ("claude", "m-1")]


@pytest.mark.parametrize("body, field", [
    ('enabled = "yes"', "enabled"),
    ('writer = "robot"', "writer"),
    ('writer = "claude"\nbackup_writer = "claude"', "backup_writer"),
    ('writer_model = "-x; rm"', "writer_model"),
    ('writer = "command"', "command"),
    ('command = ["tool", "--yolo"]', "command"),
    ('command = "tool -p"', "command"),
    ('working_tokens = 5', "working_tokens"),
    ('side_models = ["bad model"]', "side_models"),
    ('wroter = "claude"', "unknown keys"),
])
def test_context_keeper_bad_values_are_named(_assistant_settings, body, field):
    live = _keeper(_assistant_settings, body + "\n")
    with pytest.raises(live.SettingsError, match=field):
        live.load()


def test_example_settings_file_is_valid_and_keeps_the_keeper_off():
    import tomllib
    from pathlib import Path
    from lib import settings as live

    text = (Path(__file__).resolve().parents[2] / "assistant.example.toml").read_text(encoding="utf-8")
    data = live.check(tomllib.loads(text))
    assert data["context_keeper"] == live.CONTEXT_KEEPER_DEFAULTS
