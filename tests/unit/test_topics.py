from datetime import datetime
from pathlib import Path

import pytest

from lib.topics_core import (
    TopicStore,
    allowed_formats,
    md_to_html,
    next_slot,
    normalize_format,
    parse_topics,
    validate_shortlist,
)
import topics
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def test_parse_and_validate_shortlist_downgrades_medium_for_person1():
    text = """
```json
{"topics":[
  {"title":"A","angle":"a","why_now":"now","format":"medium","format_reason":"deep","sources":["https://ex.com"]},
  {"title":"B","angle":"b","why_now":"now","format":"linkedin-post","format_reason":"sharp","sources":[]},
  {"title":"C","angle":"c","why_now":"now","format":"linkedin-article","format_reason":"framework","sources":[]},
  {"title":"D","angle":"d","why_now":"now","format":"post","format_reason":"story","sources":[]},
  {"title":"E","angle":"e","why_now":"now","format":"article","format_reason":"explainer","sources":[]},
  {"title":"F","angle":"f","why_now":"now","format":"post","format_reason":"extra","sources":[]}
]}
```
"""
    payload = parse_topics(text)
    items = validate_shortlist(payload, "person1")
    assert len(items) == 5
    assert items[0]["format"] == "linkedin-article"
    assert "medium" not in allowed_formats("person1")
    assert "medium" in allowed_formats("person2")


def test_topic_store_idea_shortlist_history(tmp_path):
    store = TopicStore(tmp_path / "topics.json")
    store.add_idea("later idea")
    assert len(store.list_ideas()) == 1
    store.set_shortlist([{"title": "T", "format": "linkedin-post", "angle": "a"}])
    assert store.shortlist()["items"][0]["title"] == "T"
    store.record_pick(title="T", fmt="linkedin-post", angle="a")
    assert store.history()[-1]["title"] == "T"
    assert store.drop_idea(1)["text"] == "later idea"


def test_next_slot_linkedin_and_medium_edges():
    wed_early = datetime(2026, 11, 4, 13, 0, tzinfo=IST)  # Wednesday
    same = next_slot("linkedin-post", wed_early)
    assert same.weekday() == 2
    assert same.hour == 16
    assert same.day == 4

    wed_late = datetime(2026, 11, 4, 14, 30, tzinfo=IST)
    nxt = next_slot("linkedin-post", wed_late)
    assert nxt.weekday() == 2
    assert nxt.day == 11

    thu_evening = datetime(2026, 11, 5, 19, 0, tzinfo=IST)  # Thursday
    med = next_slot("medium", thu_evening)
    assert med.weekday() == 3
    assert med.hour == 18
    assert med.day == 12


def test_md_to_html_keeps_headings_and_links():
    html = md_to_html("# Title\n\nSee [docs](https://example.com).\n\n## Section\n")
    assert "<h1" in html
    assert "<h2" in html
    assert 'href="https://example.com"' in html


def test_pick_builds_research_job_with_then(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    writing = profile / "workspace" / "writing"
    writing.mkdir(parents=True)
    (writing / "topics-profile.md").write_text("pillars", encoding="utf-8")
    store = TopicStore(writing / "topics.json")
    store.set_shortlist(
        [
            {
                "title": "Ship the weekly ritual",
                "angle": "ops cadence",
                "format": "medium",
                "why_now": "fresh",
                "format_reason": "deep",
                "sources": [],
            }
        ]
    )
    spawned = []
    monkeypatch.setattr(topics, "spawn_worker", lambda: spawned.append(True))
    monkeypatch.setattr(topics, "resolve_profile_dir", lambda start=None: profile)
    payload = topics.cmd_pick(profile, index=1)
    assert payload["kind"] == "research"
    assert payload["then"]["format"] == "medium"
    assert payload["then"]["kind"] == "article"
    assert payload["then"]["topic"] == "Ship the weekly ritual"
    assert spawned


def test_pick_medium_refused_for_person1(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace" / "writing").mkdir(parents=True)
    monkeypatch.setattr(topics, "resolve_profile_dir", lambda start=None: profile)
    with pytest.raises(SystemExit):
        topics.cmd_pick(profile, topic="Heritage bill", fmt="medium")


def test_normalize_format_aliases():
    assert normalize_format("post") == "linkedin-post"
    assert normalize_format("blog") == "linkedin-article"
    assert normalize_format("Medium") == "medium"


def test_inline_delegates_to_docdesk(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    from lib.docdesk_core import register_doc

    meta = register_doc(
        profile,
        title="Inline piece",
        kind="article",
        text="# Title\n\nBody one.\n\nBody two.\n",
        source_job="jobxyz",
    )
    shown = {"sent": True, "doc": meta["id"], "messages": 3}

    import docdesk

    monkeypatch.setattr(docdesk, "cmd_show", lambda *a, **k: shown)
    monkeypatch.setattr(topics, "resolve_profile_dir", lambda start=None: profile)
    result = topics.cmd_inline(profile, "jobxyz")
    assert result["job"] == "jobxyz"
    assert result["doc"] == meta["id"]
    assert result["sent"] is True
