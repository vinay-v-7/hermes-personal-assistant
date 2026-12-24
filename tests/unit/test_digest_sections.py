"""Digest sections picked per person, city-based offline events, no helper, and one person."""
from __future__ import annotations

from datetime import date

import pytest

import digest
from lib import settings
from tests.unit.conftest import settings_text


def dated(title: str, url: str, **extra):
    row = {"title": title, "url": url, "published": "2026-12-19", "score": 8}
    row.update(extra)
    return row


def empty_selected():
    return {key: [] for key in ("articles", "news", "videos", "instagram", "jobs", "fellowships", "events")}


def write(path, text):
    path.write_text(text, encoding="utf-8")
    settings._cache = None


def test_sections_default_to_reading_and_videos(_assistant_settings):
    text = settings_text().replace('digest_sections = ["articles", "news", "videos", "jobs", "fellowships"]\n', "")
    write(_assistant_settings, text)
    assert digest.sections_for("person1") == ("articles", "news", "videos")


def test_unpicked_sections_do_not_appear(_assistant_settings):
    selected = empty_selected()
    selected["jobs"] = [dated("Role", "https://j/1")]
    text = digest.format_digest(profile="person1", selected=selected, day_summary="Today", instagram_failed=True)
    assert "Jobs" in text
    assert "Instagram" not in text  # not picked by person1
    assert "Events" not in text and "Weekend" not in text
    text2 = digest.format_digest(profile="person2", selected=selected, day_summary="Today", instagram_failed=False)
    assert "Jobs" not in text2  # person2 did not pick jobs


def test_groups_follow_picked_sections(_assistant_settings):
    assert digest.groups_for("person1") == ["reading", "videos", "openings"]
    assert digest.groups_for("person2") == ["reading", "videos", "instagram", "events"]


def test_no_sections_picked_means_no_groups(_assistant_settings):
    text = settings_text().replace(
        'digest_sections = ["articles", "news", "videos", "jobs", "fellowships"]', "digest_sections = []")
    write(_assistant_settings, text)
    assert digest.groups_for("person1") == []


def test_no_city_means_no_offline_events(_assistant_settings):
    write(_assistant_settings, settings_text().replace('city = "Riverton"', 'city = ""'))
    weekend = (date(2026, 12, 19), date(2026, 12, 20))
    rows = [
        {"url": "https://e/1", "date": "2026-12-19", "mode": "offline", "city": "Riverton",
         "venue": "Hall", "price": 0, "score": 8},
        {"url": "https://e/2", "date": "2026-12-19", "mode": "online", "city": "", "venue": "",
         "price": 0, "score": 8},
    ]
    kept = digest.select_events(rows, weekend, set(), max_price=500)
    assert [row["url"] for row in kept] == ["https://e/2"]


def test_home_city_match_ignores_case(_assistant_settings):
    assert digest.is_home_city({"city": "RIVERTON", "venue": ""})
    assert not digest.is_home_city({"city": "Elsewhere", "venue": "Hall"})


def test_events_prompt_reads_the_settings(_assistant_settings):
    prompt = digest.build_group_prompt(
        "events",
        "## Events\nMeet people",
        set(),
        today=date(2026, 12, 15),
        weekend=(date(2026, 12, 19), date(2026, 12, 20)),
        profile="person2",
    )
    assert "software engineers" in prompt
    assert "at most 500 USD" in prompt
    assert "Riverton only" in prompt
    assert "ProductTank" not in prompt and "Townscript" not in prompt


def test_news_edition_follows_general_settings(_assistant_settings):
    assert digest.news_edition() == "hl=en-US&gl=US&ceid=US:en"


def test_greeting_uses_settings_or_address(_assistant_settings):
    assert digest.greeting_for("person2") == "Good morning, Sam."
    write(_assistant_settings, settings_text().replace('address = "Sam"', 'address = "Sam"\ngreeting = "Hi Sam."'))
    assert digest.greeting_for("person2") == "Hi Sam."


def test_no_helper_queues_nothing_and_says_so(_assistant_settings, tmp_path, monkeypatch):
    home = tmp_path / "profiles" / "person2"
    home.mkdir(parents=True)
    write(_assistant_settings, settings_text().replace('[general]', '[general]').replace(
        '[[people]]\nslug = "person1"', '[overflow]\nhelper = "none"\npolish = "none"\n\n[[people]]\nslug = "person1"', 1))
    assert digest.helper_on() is False
    topics = digest.topics_path(home)
    topics.write_text("## Topics\n- news: Things\n", encoding="utf-8")

    queued = []
    monkeypatch.setattr(digest, "new_job", lambda **kw: queued.append(kw) or {"id": "x", "queued_at": "now"})
    monkeypatch.setattr(digest, "spawn_worker", lambda: queued.append("spawned"))
    monkeypatch.setattr(digest, "fetch_news_rss", lambda *a, **k: [dated("N", "https://n/1")])
    monkeypatch.setattr(digest, "search_videos", lambda *a, **k: [])
    monkeypatch.setattr(digest, "resolve_profile_name", lambda profile_dir: "person2")
    result = digest.cmd_prepare(home, runner=lambda *a, **k: "", opener=None, probe=None)
    assert queued == []
    assert result["jobs"] == {}


def test_one_person_digest_has_no_second_person(_assistant_settings):
    write(_assistant_settings, settings_text().split("[[people]]")[0] + "[[people]]" + settings_text().split("[[people]]")[1])
    assert settings.slugs() == ("person1",)
    text = digest.format_digest(profile="person1", selected=empty_selected(), day_summary="Today", instagram_failed=False)
    assert "Sam" not in text and "Nova" not in text
