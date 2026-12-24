from datetime import date

from digest import (
    cmd_send,
    drop_seen,
    format_digest,
    fresh_rank,
    load_seen,
    normalise_url,
    parse_payload,
    reset_seen,
    select_items,
)
import digest


TODAY = date(2026, 11, 10)


def dated(title: str, url: str, *, published: str, score: int = 5, **extra):
    row = {"title": title, "url": url, "published": published, "score": score}
    row.update(extra)
    return row


def test_parse_payload_from_fenced_json():
    text = "here you go\n```json\n{\"articles\":[{\"title\":\"A\",\"url\":\"https://ex.com/a\"}],\"instagram_status\":\"ok\"}\n```\n"
    payload = parse_payload(text)
    assert payload["articles"][0]["title"] == "A"


def test_normalise_and_dedupe():
    seen = {normalise_url("https://WWW.Example.com/Path/")}
    items = [
        {"title": "A", "url": "https://example.com/Path"},
        {"title": "B", "url": "https://other.com/b"},
        {"title": "B again", "url": "https://other.com/b"},
    ]
    kept = drop_seen(items, seen)
    assert [item["title"] for item in kept] == ["B"]


def test_caps_and_person1_extras():
    payload = {
        "articles": [
            dated(f"a{i}", f"https://a/{i}", published="2026-11-05", score=10 - i)
            for i in range(8)
        ],
        "news": [
            dated(f"n{i}", f"https://n/{i}", published="2026-11-08", score=10 - i)
            for i in range(10)
        ],
        "videos": [
            dated(
                f"v{i}",
                f"https://www.youtube.com/watch?v=vid{i}",
                published="2026-11-05",
                score=10 - i,
                duration_sec=300,
            )
            for i in range(8)
        ],
        "instagram": [
            dated(
                f"i{i}",
                f"https://www.instagram.com/reel/code{i}/",
                published="2026-11-05",
                score=10 - i,
            )
            for i in range(8)
        ],
        "jobs": [
            dated(f"j{i}", f"https://j/{i}", published="2026-10-20", score=10 - i)
            for i in range(8)
        ],
        "fellowships": [
            dated(f"f{i}", f"https://f/{i}", published="2026-10-20", score=10 - i)
            for i in range(8)
        ],
        "instagram_status": "ok",
    }
    p1 = select_items(payload, profile="person1", seen=set(), today=TODAY)
    p2 = select_items(payload, profile="person2", seen=set(), today=TODAY)
    assert len(p1["articles"]) == 2
    assert len(p1["news"]) == 3
    assert len(p1["videos"]) == 2
    assert p1["instagram"] == []  # person1 did not pick instagram
    assert len(p1["jobs"]) == 5
    assert len(p1["fellowships"]) == 5
    assert len(p2["articles"]) == 2
    assert len(p2["news"]) == 3
    assert len(p2["videos"]) == 2
    assert len(p2["instagram"]) == 2
    assert p2["jobs"] == []
    assert p2["fellowships"] == []


def test_age_windows_and_deadline():
    articles = fresh_rank(
        [
            dated("fresh", "https://a/1", published="2026-10-28", score=5),
            dated("old", "https://a/2", published="2026-10-20", score=9),
            {"title": "undated", "url": "https://a/3", "score": 10},
        ],
        "articles",
        TODAY,
    )
    assert [row["title"] for row in articles] == ["fresh"]

    news = fresh_rank(
        [
            dated("week", "https://n/1", published="2026-11-04", score=5),
            dated("older", "https://n/2", published="2026-10-30", score=9),
        ],
        "news",
        TODAY,
    )
    assert [row["title"] for row in news] == ["week"]

    jobs = fresh_rank(
        [
            dated(
                "open",
                "https://j/1",
                published="2026-10-20",
                deadline="2026-11-20",
                score=5,
            ),
            dated(
                "closed",
                "https://j/2",
                published="2026-10-20",
                deadline="2026-11-01",
                score=9,
            ),
            {"title": "undated job", "url": "https://j/3", "score": 8},
            dated("stale", "https://j/4", published="2026-09-01", score=10),
        ],
        "jobs",
        TODAY,
    )
    assert [row["title"] for row in jobs] == ["open", "undated job"]
    assert jobs[1]["undated"] is True


def test_sort_order_score_then_published():
    ranked = fresh_rank(
        [
            dated("low-new", "https://a/1", published="2026-11-09", score=3),
            dated("high-old", "https://a/2", published="2026-11-01", score=9),
            dated("high-new", "https://a/3", published="2026-11-08", score=9),
        ],
        "articles",
        TODAY,
    )
    assert [row["title"] for row in ranked] == ["high-new", "high-old", "low-new"]


def test_empty_openings_and_instagram_failure_lines():
    selected = {
        "articles": [dated("A", "https://a/1", published="2026-11-05")],
        "news": [],
        "videos": [dated("V", "https://v/1", published="2026-11-05")],
        "instagram": [],
        "jobs": [],
        "fellowships": [],
        "instagram_status": "failed",
    }
    openings = format_digest(
        profile="person1",
        selected=selected,
        day_summary="Today:\n- None",
        instagram_failed=True,
    )
    assert "Good morning, Alex." in openings
    assert "News" in openings
    assert "No new openings today" in openings
    assert "Fellowships, workshops and camps" in openings
    assert "Instagram" not in openings  # person1 did not pick instagram
    assert "date not confirmed" not in openings

    reels = format_digest(
        profile="person2",
        selected=selected,
        day_summary="Today:\n- None",
        instagram_failed=True,
    )
    assert "No new reels today" in reels
    assert reels.index("Instagram") < reels.index("Couldn't fetch Instagram videos today")
    assert "Jobs" not in reels  # person2 did not pick jobs


def test_undated_job_flagged_in_format():
    selected = {
        "articles": [],
        "news": [],
        "videos": [],
        "instagram": [],
        "jobs": [{"title": "Role", "url": "https://j/1", "undated": True}],
        "fellowships": [],
    }
    text = format_digest(
        profile="person1",
        selected=selected,
        day_summary="Today:\n- None",
        instagram_failed=False,
    )
    assert "date not confirmed" in text


def test_news_for_both_profiles():
    payload = {
        "articles": [],
        "news": [dated("N", "https://n/1", published="2026-11-08", score=8)],
        "videos": [],
        "instagram": [
            dated("I", "https://www.instagram.com/reel/abc/", published="2026-11-05", score=7)
        ],
        "jobs": [dated("J", "https://j/1", published="2026-10-20", score=6)],
        "fellowships": [dated("F", "https://f/1", published="2026-10-20", score=6)],
        "instagram_status": "ok",
    }
    p1 = select_items(payload, profile="person1", seen=set(), today=TODAY)
    p2 = select_items(payload, profile="person2", seen=set(), today=TODAY)
    assert p1["news"] and p2["news"]
    assert p2["instagram"] and not p1["instagram"]
    assert p1["jobs"] and p1["fellowships"]
    assert p2["jobs"] == [] and p2["fellowships"] == []


def test_reset_seen(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text('{"urls":["https://a/1"]}', encoding="utf-8")
    assert load_seen(path)
    reset_seen(path)
    assert load_seen(path) == set()


def test_unparsable_result_shows_reason(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    profile = home / "profiles" / "person2"
    (profile / "workspace" / "digest").mkdir(parents=True)
    (profile / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    pending = profile / "workspace" / "digest" / "pending.json"
    pending.write_text('{"id":"job1"}', encoding="utf-8")
    result = home / "overflow" / "person2" / "results"
    result.mkdir(parents=True)
    result_path = result / "job1.txt"
    result_path.write_text("WebSearch and WebFetch were denied (don't ask mode)", encoding="utf-8")
    monkeypatch.setattr(
        digest,
        "wait_for_job",
        lambda profile, job_id, timeout_sec=0: {
            "id": job_id,
            "state": "done",
            "result_path": str(result_path),
        },
    )
    monkeypatch.setattr(digest, "day_summary", lambda profile_dir, when=None: "Today:\n- None")
    sent = []
    monkeypatch.setattr(digest, "send_text", lambda profile_dir, text: sent.append(text))
    monkeypatch.setattr(digest, "resolve_profile_name", lambda profile_dir: "person2")
    out = cmd_send(profile, wait_sec=1)
    assert out["ok"] is False
    assert "collector returned no list" in out["reason"]
    assert "WebSearch" in out["reason"]
    assert "Reading list unavailable today (collector returned no list" in sent[0]


def test_youtube_links_stay_distinct_in_seen_log():
    a = normalise_url("https://www.youtube.com/watch?v=AAA&t=30s&si=x")
    b = normalise_url("https://youtube.com/watch?v=BBB")
    assert a != b
    assert a == "https://youtube.com/watch?v=AAA"
    assert normalise_url("https://youtu.be/AAA?si=y") == a
    assert normalise_url("https://www.youtube.com/shorts/AAA") == a
    # The old bare key must not block real videos.
    seen = {normalise_url("https://youtube.com/watch")}
    kept = drop_seen([{"title": "V", "url": "https://www.youtube.com/watch?v=CCC"}], seen)
    assert [row["title"] for row in kept] == ["V"]


def test_query_kept_but_tracking_dropped():
    assert normalise_url("https://ex.com/?p=1&utm_source=x") == normalise_url("https://ex.com/?p=1")
    assert normalise_url("https://ex.com/?p=1") != normalise_url("https://ex.com/?p=2")
    assert normalise_url("https://www.instagram.com/p/CODE/?igsh=abc") == (
        "https://instagram.com/reel/CODE"
    )


def test_videos_youtube_only_and_under_five_minutes():
    payload = {
        "videos": [
            dated("short", "https://www.youtube.com/watch?v=s1", published="2026-11-05",
                  score=9, duration_sec=280),
            dated("too long", "https://www.youtube.com/watch?v=t1", published="2026-11-05",
                  score=10, duration_sec=420),
            dated("masterclass", "https://www.youtube.com/watch?v=m1", published="2026-11-05",
                  score=10, duration_sec=5400),
            dated("not youtube", "https://vimeo.com/123", published="2026-11-05",
                  score=10, duration_sec=200),
            dated("unknown length", "https://www.youtube.com/watch?v=u1",
                  published="2026-11-05", score=10),
        ],
    }
    out = select_items(payload, profile="person2", seen=set(), today=TODAY)
    assert [row["title"] for row in out["videos"]] == ["short"]


def test_probe_overrides_collector_date_and_length():
    facts = {
        "https://www.youtube.com/watch?v=a": {"duration_sec": 3600, "published": "2026-11-08"},
        "https://www.youtube.com/watch?v=b": {"duration_sec": 240, "published": "2026-11-09"},
        "https://www.youtube.com/watch?v=c": {"duration_sec": 300, "published": "2023-01-01"},
    }
    payload = {
        "videos": [
            # Collector said 5 min, probe says an hour.
            dated("a", "https://www.youtube.com/watch?v=a", published="2026-11-08",
                  score=9, duration_sec=300),
            # Collector gave no length; probe fills it.
            dated("b", "https://www.youtube.com/watch?v=b", published="2026-11-09", score=8),
            # Probe shows it is older than 730 days.
            dated("c", "https://www.youtube.com/watch?v=c", published="2026-11-08",
                  score=10, duration_sec=300),
            # Probe can't read it: fall back to collector length.
            dated("d", "https://www.youtube.com/watch?v=d", published="2026-11-07",
                  score=7, duration_sec=200),
        ],
    }
    out = select_items(payload, profile="person2", seen=set(), today=TODAY, probe=facts.get)
    assert [row["title"] for row in out["videos"]] == ["b", "d"]
    assert out["videos"][0]["duration_sec"] == 240


def test_score_floor_and_best_two():
    payload = {
        "articles": [
            dated("best", "https://a/1", published="2026-11-05", score=9),
            dated("good", "https://a/2", published="2026-11-09", score=7),
            dated("better", "https://a/3", published="2026-11-01", score=8),
            dated("meh", "https://a/4", published="2026-11-09", score=5),
        ],
        "news": [dated("weak", "https://n/1", published="2026-11-09", score=4)],
    }
    out = select_items(payload, profile="person2", seen=set(), today=TODAY)
    assert [row["title"] for row in out["articles"]] == ["best", "better"]
    assert out["news"] == []


def test_prompts_are_per_group():
    seen = {
        "https://youtube.com/watch?v=old",
        "https://instagram.com/reel/old",
        "https://blog.example/post",
    }
    groups = digest.groups_for("person1")
    assert groups == ["reading", "videos", "openings"]
    assert digest.groups_for("person2") == ["reading", "videos", "instagram", "events"]
    candidates = [
        {
            "title": "RICE explained",
            "url": "https://www.youtube.com/watch?v=abc",
            "channel": "PM School",
            "duration_sec": 180,
        }
    ]
    videos = digest.build_group_prompt(
        "videos",
        "PM, AI",
        seen,
        today=TODAY,
        video_candidates=candidates,
    )
    assert "under 5 minutes" in videos
    assert "No tool use" in videos
    assert "yt-dlp" not in videos
    assert "RICE explained" in videos
    assert "watch?v=old" in videos and "blog.example" not in videos
    reading = digest.build_group_prompt(
        "reading",
        "PM, AI",
        seen,
        today=TODAY,
        news_phrases=["SaaS funding", "AI agents"],
    )
    assert "blog.example" in reading and "watch?v=old" not in reading
    assert "score 6 or higher" in reading
    assert "SaaS funding" in reading


def _send_env(tmp_path, monkeypatch, pending_text):
    home = tmp_path / "hermes"
    profile = home / "profiles" / "person2"
    (profile / "workspace" / "digest").mkdir(parents=True)
    (profile / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    (profile / "workspace" / "digest" / "pending.json").write_text(pending_text, encoding="utf-8")
    results = home / "overflow" / "person2" / "results"
    results.mkdir(parents=True)
    monkeypatch.setattr(digest, "day_summary", lambda profile_dir, when=None: "Today:\n- None")
    sent = []
    monkeypatch.setattr(digest, "send_text", lambda profile_dir, text: sent.append(text))
    monkeypatch.setattr(digest, "resolve_profile_name", lambda profile_dir: "person2")
    return profile, results, sent


def test_send_merges_groups_and_flags_failed_one(tmp_path, monkeypatch):
    import json as _json

    profile, results, sent = _send_env(
        tmp_path,
        monkeypatch,
        '{"jobs":{"reading":"r1","videos":"v1","instagram":"i1"}}',
    )
    today = digest.now_local().date().isoformat()
    (results / "r1.txt").write_text(
        _json.dumps(
            {
                "articles": [{"title": "Art", "url": "https://a.example/1",
                              "published": today, "score": 8}],
                "news": [{"title": "Nws", "url": "https://n.example/1",
                          "published": today, "score": 8}],
                # Stray key from the wrong group is ignored.
                "videos": [{"title": "Stray", "url": "https://www.youtube.com/watch?v=x",
                            "published": today, "score": 10, "duration_sec": 100}],
            }
        ),
        encoding="utf-8",
    )
    (results / "v1.txt").write_text(
        _json.dumps(
            {"videos": [{"title": "Vid", "url": "https://www.youtube.com/watch?v=ok",
                         "published": today, "score": 8, "duration_sec": 240}]}
        ),
        encoding="utf-8",
    )
    states = {
        "r1": {"state": "done", "result_path": str(results / "r1.txt")},
        "v1": {"state": "done", "result_path": str(results / "v1.txt")},
        "i1": {"state": "failed", "error": "claude exited 1"},
    }
    monkeypatch.setattr(
        digest,
        "wait_for_job",
        lambda profile, job_id, timeout_sec=0: {"id": job_id, **states[job_id]},
    )
    out = cmd_send(profile, wait_sec=1, probe=None)
    assert out["ok"] is True
    assert out["counts"]["articles"] == 1 and out["counts"]["news"] == 1
    assert out["counts"]["videos"] == 1
    assert out["unavailable"] == ["instagram"]
    text = sent[0]
    assert "Vid" in text and "Stray" not in text
    assert "4:00 long" in text
    assert "Couldn't fetch Instagram videos today" in text


def test_topic_phrases_sections_and_fallback():
    text = (
        "# Topics\n\n"
        "Architecture, conservation.\n\n"
        "## News searches\n"
        "- ASI conservation\n"
        "- INTACH\n\n"
        "## Video concepts\n"
        "- lime mortar\n"
        "- stone masonry repair\n"
    )
    phrases = digest.topic_phrases(text)
    assert phrases["news"] == ["ASI conservation", "INTACH"]
    assert phrases["videos"] == ["lime mortar", "stone masonry repair"]
    fallback = digest.topic_phrases("Product management, AI, SaaS\n")
    assert fallback["news"] == ["Product management", "AI", "SaaS"]
    assert fallback["videos"] == ["Product management", "AI", "SaaS"]


def test_phrases_for_day_rotates():
    phrases = [f"c{i}" for i in range(10)]
    day_a = digest.phrases_for_day(phrases, date(2026, 11, 10), count=3)
    day_b = digest.phrases_for_day(phrases, date(2026, 11, 11), count=3)
    assert len(day_a) == 3 and len(day_b) == 3
    assert day_a != day_b


def test_search_videos_filters_and_probes():
    lines = [
        '{"id":"keep","title":"Lime mortar basics","duration":180,"view_count":100,"channel":"A"}',
        '{"id":"long","title":"Hour talk","duration":4000,"view_count":999,"channel":"B"}',
        '{"id":"old","title":"Old mortar tip","duration":120,"view_count":50,"channel":"C"}',
        '{"id":"dup","title":"Lime mortar basics again","duration":200,"view_count":10,"channel":"D"}',
    ]

    def runner(argv):
        assert "ytsearch15:" in argv[-1]
        assert argv[-1].endswith("explained") or "explained" in argv[-1]
        return "\n".join(lines)

    facts = {
        "https://www.youtube.com/watch?v=keep": {
            "duration_sec": 180,
            "published": "2026-10-01",
        },
        "https://www.youtube.com/watch?v=old": {
            "duration_sec": 120,
            "published": "2023-01-01",
        },
        "https://www.youtube.com/watch?v=dup": {
            "duration_sec": 200,
            "published": "2026-10-02",
        },
    }
    out = digest.search_videos(
        ["lime mortar"],
        seen=set(),
        today=TODAY,
        runner=runner,
        probe=facts.get,
    )
    assert [row["title"] for row in out] == ["Lime mortar basics", "Lime mortar basics again"]
    assert all(row["duration_sec"] <= 300 for row in out)


def test_fetch_news_rss_parses_items():
    xml = """<?xml version="1.0"?>
    <rss><channel>
      <item>
        <title>Heritage repair funded</title>
        <link>https://news.example/1</link>
        <pubDate>Sat, 08 Nov 2026 10:00:00 GMT</pubDate>
        <source>The Hindu</source>
      </item>
      <item>
        <title>Old story</title>
        <link>https://news.example/old</link>
        <pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate>
      </item>
    </channel></rss>
    """

    def opener(url):
        assert "news.google.com/rss/search" in url
        assert "ASI" in url or "ASI" in url.replace("+", " ")
        return xml

    rows = digest.fetch_news_rss(["ASI conservation"], opener=opener, today=TODAY)
    assert len(rows) == 1
    assert rows[0]["title"] == "Heritage repair funded"
    assert rows[0]["source"] == "The Hindu"
    assert rows[0]["published"] == "2026-11-08"


def test_videos_fill_when_rank_job_fails(tmp_path, monkeypatch):
    import json as _json

    profile, results, sent = _send_env(
        tmp_path,
        monkeypatch,
        '{"jobs":{"reading":"r1","videos":"v1","instagram":"i1"}}',
    )
    today = digest.now_local().date().isoformat()
    candidates = {
        "news": [],
        "videos": [
            {
                "title": "RICE prioritisation",
                "url": "https://www.youtube.com/watch?v=rice1",
                "published": today,
                "duration_sec": 200,
                "view_count": 1000,
                "channel": "PM",
                "score": 0,
            },
            {
                "title": "North star metric",
                "url": "https://www.youtube.com/watch?v=nsm1",
                "published": today,
                "duration_sec": 180,
                "view_count": 500,
                "channel": "PM",
                "score": 0,
            },
        ],
    }
    (profile / "workspace" / "digest" / "candidates.json").write_text(
        _json.dumps(candidates),
        encoding="utf-8",
    )
    (results / "r1.txt").write_text(
        _json.dumps(
            {
                "articles": [{"title": "Art", "url": "https://a.example/1",
                              "published": today, "score": 8}],
                "news": [{"title": "Nws", "url": "https://n.example/1",
                          "published": today, "score": 8}],
            }
        ),
        encoding="utf-8",
    )
    states = {
        "r1": {"state": "done", "result_path": str(results / "r1.txt")},
        "v1": {"state": "failed", "error": "Bash tool was denied"},
        "i1": {"state": "failed", "error": "claude exited 1"},
    }
    monkeypatch.setattr(
        digest,
        "wait_for_job",
        lambda profile, job_id, timeout_sec=0: {"id": job_id, **states[job_id]},
    )
    out = cmd_send(profile, wait_sec=1, probe=None)
    assert out["ok"] is True
    assert out["counts"]["videos"] == 2
    assert "RICE prioritisation" in sent[0]
    assert "Videos (under 5 min)" in sent[0]


def test_news_tops_up_from_rss_and_auth_note(tmp_path, monkeypatch):
    import json as _json

    profile, results, sent = _send_env(
        tmp_path,
        monkeypatch,
        '{"jobs":{"reading":"r1","videos":"v1","instagram":"i1"}}',
    )
    today = digest.now_local().date()
    today_s = today.isoformat()
    (profile / "workspace" / "digest" / "topics.md").write_text(
        "## News searches\n- product management\n- SaaS funding\n\n"
        "## Video concepts\n- RICE\n",
        encoding="utf-8",
    )
    candidates = {
        "news": [
            {
                "title": "SaaS funding round closes",
                "url": "https://rss.example/1",
                "published": today_s,
                "source": "Tech",
                "score": 0,
            },
            {
                "title": "Product management trends",
                "url": "https://rss.example/2",
                "published": today_s,
                "source": "Tech",
                "score": 0,
            },
            {
                "title": "Another SaaS story",
                "url": "https://rss.example/3",
                "published": today_s,
                "source": "Tech",
                "score": 0,
            },
        ],
        "videos": [],
    }
    (profile / "workspace" / "digest" / "candidates.json").write_text(
        _json.dumps(candidates),
        encoding="utf-8",
    )
    (results / "r1.txt").write_text(
        _json.dumps(
            {
                "articles": [],
                "news": [
                    {
                        "title": "Model news only",
                        "url": "https://n.example/model",
                        "published": today_s,
                        "score": 8,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (results / "v1.txt").write_text('{"videos":[]}', encoding="utf-8")
    states = {
        "r1": {"state": "done", "result_path": str(results / "r1.txt")},
        "v1": {"state": "done", "result_path": str(results / "v1.txt")},
        "i1": {"state": "failed", "error": "claude exited 1"},
    }
    monkeypatch.setattr(
        digest,
        "wait_for_job",
        lambda profile, job_id, timeout_sec=0: {"id": job_id, **states[job_id]},
    )
    out = cmd_send(profile, wait_sec=1, probe=None)
    assert out["counts"]["news"] == 3
    assert "Model news only" in sent[0]


def test_news_from_rss_alone_on_auth_failure(tmp_path, monkeypatch):
    import json as _json

    profile, results, sent = _send_env(
        tmp_path,
        monkeypatch,
        '{"jobs":{"reading":"r1","videos":"v1","instagram":"i1"}}',
    )
    today_s = digest.now_local().date().isoformat()
    (profile / "workspace" / "digest" / "topics.md").write_text(
        "## News searches\n- product management\n\n## Video concepts\n- RICE\n",
        encoding="utf-8",
    )
    candidates = {
        "news": [
            {
                "title": f"Backup news {i}",
                "url": f"https://rss.example/{i}",
                "published": today_s,
                "source": "Tech",
                "score": 0,
            }
            for i in range(1, 5)
        ],
        "videos": [
            {
                "title": "RICE clip",
                "url": "https://www.youtube.com/watch?v=rice2",
                "published": today_s,
                "duration_sec": 150,
                "view_count": 100,
                "score": 0,
            },
            {
                "title": "PLG clip",
                "url": "https://www.youtube.com/watch?v=plg2",
                "published": today_s,
                "duration_sec": 160,
                "view_count": 90,
                "score": 0,
            },
        ],
    }
    (profile / "workspace" / "digest" / "candidates.json").write_text(
        _json.dumps(candidates),
        encoding="utf-8",
    )
    states = {
        "r1": {"state": "failed", "error": "OAuth session expired; please authenticate"},
        "v1": {"state": "failed", "error": "OAuth session expired; please authenticate"},
        "i1": {"state": "failed", "error": "OAuth session expired; please authenticate"},
    }
    monkeypatch.setattr(
        digest,
        "wait_for_job",
        lambda profile, job_id, timeout_sec=0: {"id": job_id, **states[job_id]},
    )
    out = cmd_send(profile, wait_sec=1, probe=None)
    assert out["ok"] is True
    assert out["counts"]["news"] == 3
    assert out["counts"]["videos"] == 2
    text = sent[0]
    assert "Backup news" in text
    assert "Collector sign-in expired" in text
    assert "Fix: run `claude`" in text


def test_target_weekend_each_weekday():
    # Mon 15 Dec 2025 through Sun 21 Dec 2025
    days = [date(2025, 12, d) for d in range(15, 22)]
    expected = {
        0: (date(2025, 12, 20), date(2025, 12, 21)),  # Mon -> this weekend
        1: (date(2025, 12, 20), date(2025, 12, 21)),
        2: (date(2025, 12, 20), date(2025, 12, 21)),
        3: (date(2025, 12, 20), date(2025, 12, 21)),
        4: (date(2025, 12, 20), date(2025, 12, 21)),
        5: (date(2025, 12, 27), date(2025, 12, 28)),  # Sat -> next
        6: (date(2025, 12, 27), date(2025, 12, 28)),  # Sun -> next
    }
    for day in days:
        assert digest.target_weekend(day) == expected[day.weekday()]


def test_groups_for_events_person2_only():
    assert "events" in digest.groups_for("person2")
    assert "events" not in digest.groups_for("person1")
    assert digest.groups_for("person2")[-1] == "events"


def test_events_prompt_networking_aim_and_no_seen():
    sat, sun = date(2026, 12, 19), date(2026, 12, 20)
    seen = {"https://blog.example/old", "https://meetup.com/old"}
    prompt = digest.build_group_prompt(
        "events",
        "## Events\nMeet PMs",
        seen,
        today=date(2026, 12, 15),
        weekend=(sat, sun),
        profile="person2",
    )
    assert "Saturday 19 Dec 2026" in prompt
    assert "Sunday 20 Dec 2026" in prompt
    assert "Riverton" in prompt
    assert "500" in prompt
    assert "meet other people in the same field" in prompt
    assert "webinars" in prompt.lower()
    assert "Seen URLs" not in prompt
    assert "blog.example" not in prompt
    assert "meetup.com/old" not in prompt


def _event(
    title,
    url,
    *,
    day,
    mode="offline",
    city="Riverton",
    venue="Central Hall",
    price=0,
    score=8,
    start="10:00",
    **extra,
):
    row = {
        "title": title,
        "url": url,
        "date": day,
        "start_time": start,
        "mode": mode,
        "city": city,
        "venue": venue,
        "price": price,
        "format": "meetup",
        "audience": "PMs",
        "score": score,
    }
    row.update(extra)
    return row


def test_select_events_filters_sort_cap_and_new():
    sat, sun = date(2026, 12, 19), date(2026, 12, 20)
    weekend = (sat, sun)
    rows = [
        _event("Too far", "https://e/far", day="2026-12-26", score=10),
        _event("Mumbai", "https://e/mum", day="2026-12-19", city="Mumbai", score=10),
        _event("Pricey", "https://e/pricey", day="2026-12-19", price=501, score=10),
        _event("No price", "https://e/noprice", day="2026-12-19", score=10, price=None),
        _event("Low", "https://e/low", day="2026-12-19", score=5),
        _event("Online A", "https://e/on1", day="2026-12-19", mode="online", city="", venue="", score=9),
        _event("Offline A", "https://e/off1", day="2026-12-19", score=9, start="11:00"),
        _event("Offline B", "https://e/off2", day="2026-12-20", score=8),
        _event("Online B", "https://e/on2", day="2026-12-20", mode="online", city="", venue="", score=8),
        _event("Dup", "https://e/off1", day="2026-12-19", score=10),
        _event("Extra", "https://e/extra", day="2026-12-19", score=7),
        _event("Keep5", "https://e/k5", day="2026-12-20", mode="online", city="", venue="", score=7),
    ]
    # No price stated: the key is removed, so the event is dropped
    rows[3].pop("price", None)
    shown = {digest.normalise_url("https://e/off1")}
    kept = digest.select_events(rows, weekend, shown, max_price=500)
    assert len(kept) == 5
    assert [r["title"] for r in kept[:2]] == ["Offline A", "Online A"]
    assert kept[0]["new"] is False
    assert kept[1]["new"] is True
    titles = {r["title"] for r in kept}
    assert "Too far" not in titles
    assert "Mumbai" not in titles
    assert "Pricey" not in titles
    assert "No price" not in titles
    assert "Low" not in titles


def test_format_digest_events_person2_only():
    sat, sun = date(2026, 12, 19), date(2026, 12, 20)
    selected = {
        "articles": [],
        "news": [],
        "videos": [],
        "instagram": [],
        "events": [
            _event(
                "PM Mixer",
                "https://e/mix",
                day="2026-12-19",
                price=300,
                score=8,
            )
        ],
    }
    selected["events"][0]["new"] = True
    text2 = format_digest(
        profile="person2",
        selected=selected,
        day_summary="Today:\n- None",
        instagram_failed=False,
        weekend=(sat, sun),
    )
    assert "Weekend networking, Sat 19 to Sun 20 Dec" in text2
    assert "PM Mixer" in text2
    assert "Riverton" in text2
    assert "300 USD" in text2
    assert "new" in text2
    text1 = format_digest(
        profile="person1",
        selected={**selected, "jobs": [], "fellowships": []},
        day_summary="Today:\n- None",
        instagram_failed=False,
        weekend=(sat, sun),
    )
    assert "Weekend networking" not in text1
    assert "PM Mixer" not in text1


def test_send_writes_brief_and_keeps_events_out_of_seen(tmp_path, monkeypatch):
    import json as _json

    profile, results, sent = _send_env(
        tmp_path,
        monkeypatch,
        '{"jobs":{"reading":"r1","videos":"v1","instagram":"i1","events":"e1"}}',
    )
    today = digest.now_local().date()
    sat, sun = digest.target_weekend(today)
    today_s = today.isoformat()
    (results / "r1.txt").write_text(
        _json.dumps(
            {
                "articles": [
                    {
                        "title": "Art",
                        "url": "https://a.example/1",
                        "published": today_s,
                        "score": 8,
                    }
                ],
                "news": [
                    {
                        "title": "Nws",
                        "url": "https://n.example/1",
                        "published": today_s,
                        "score": 8,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (results / "v1.txt").write_text(
        _json.dumps(
            {
                "videos": [
                    {
                        "title": "Vid",
                        "url": "https://www.youtube.com/watch?v=ok",
                        "published": today_s,
                        "score": 8,
                        "duration_sec": 240,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (results / "e1.txt").write_text(
        _json.dumps(
            {
                "events": [
                    _event(
                        "PM Night",
                        "https://events.example/pm",
                        day=sat.isoformat(),
                        score=9,
                    )
                ]
            }
        ),
        encoding="utf-8",
    )
    states = {
        "r1": {"state": "done", "result_path": str(results / "r1.txt")},
        "v1": {"state": "done", "result_path": str(results / "v1.txt")},
        "i1": {"state": "failed", "error": "no ig"},
        "e1": {"state": "done", "result_path": str(results / "e1.txt")},
    }
    monkeypatch.setattr(
        digest,
        "wait_for_job",
        lambda profile, job_id, timeout_sec=0: {"id": job_id, **states[job_id]},
    )
    out = cmd_send(profile, wait_sec=1, probe=None)
    assert out["ok"] is True
    assert out["counts"]["events"] == 1
    brief = _json.loads(
        (profile / "workspace" / "digest" / "brief.json").read_text(encoding="utf-8")
    )
    assert brief["date"] == today_s
    keys = [s["key"] for s in brief["sections"]]
    assert "events" in keys
    assert "articles" in keys
    seen = digest.load_seen(profile / "workspace" / "digest" / "seen.json")
    assert digest.normalise_url("https://a.example/1") in seen
    assert digest.normalise_url("https://events.example/pm") not in seen
    shown = digest.load_events_shown(
        profile / "workspace" / "digest" / "events-shown.json"
    )
    assert digest.normalise_url("https://events.example/pm") in shown
    assert "PM Night" in sent[0]
    assert "Weekend networking" in sent[0]


def test_send_no_jobs_still_writes_brief(tmp_path, monkeypatch):
    import json as _json

    profile, _results, _sent = _send_env(tmp_path, monkeypatch, "{}")
    (profile / "workspace" / "digest" / "pending.json").unlink()
    out = cmd_send(profile, wait_sec=1, probe=None)
    assert out["ok"] is False
    brief_path = profile / "workspace" / "digest" / "brief.json"
    assert brief_path.is_file()
    brief = _json.loads(brief_path.read_text(encoding="utf-8"))
    assert brief["date"] == digest.now_local().date().isoformat()
    assert brief["summary"]
