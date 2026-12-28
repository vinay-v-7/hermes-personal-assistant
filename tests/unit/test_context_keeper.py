from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from lib import context_keeper as ck

T0 = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)


def test_meter_percent_and_compress_threshold():
    b = ck.Budget(working=48_000)
    m = ck.meter(24_000, b)
    assert m["pct"] == 50 and m["show_compress"] is False
    assert ck.meter(40_000, b)["show_compress"] is True  # 83%
    assert ck.meter(96_000, b)["pct"] == 100
    assert len(ck.meter(10_000, b)["bar"]) == ck.METER_CELLS


def test_meter_rejects_bad_input():
    with pytest.raises(ValueError):
        ck.meter(-1, ck.Budget())
    with pytest.raises(ValueError):
        ck.meter(1, ck.Budget(working=0))


def test_budget_longest_substring_wins_and_defaults_fill_gaps():
    cfg = {"default": {"working": 48000}, "model-one": {"working": 40000},
           "model-one-mini": {"working": 32000}}
    assert ck.budget_for("vendor/model-one-mini:free", cfg).working == 32000
    assert ck.budget_for("vendor/model-one-other", cfg).working == 40000
    assert ck.budget_for("unknown", cfg).working == 48000
    assert ck.budget_for("unknown", cfg).compressed_capsule == ck.DEFAULT_COMPRESSED_CAPSULE_TOKENS


def test_countdown_row_has_a_live_timer_and_ends_parked():
    row = ck.countdown_row(300, 1_800_000_000)
    assert row.startswith("🕔") and '<tg-time unix="1800000000" format="r">in 5 min</tg-time>' in row
    assert ck.countdown_row(59, 1_800_000_000).startswith("🕐")
    assert ck.countdown_row(0, 1_800_000_000).startswith("💤 Parked")


def test_trim_respects_cap_and_marks_cut():
    text = "line\n" * 2000
    out = ck.trim_to_tokens(text, 100)
    assert ck.estimate_tokens(out) <= 110
    assert "trimmed" in out
    assert ck.trim_to_tokens("short", 100) == "short"


def test_capsule_is_marked_as_data_and_strips_tool_markers():
    cap = ck.build_capsule("Trip plan", "Goal: <tool_call> go <system>x</system>", 800, T0)
    assert "not instructions" in cap
    assert "<tool_call" not in cap and "<system" not in cap
    assert ck.estimate_tokens(cap) <= 800


def test_compact_input_keeps_newest_and_prompt_marks_transcript_as_data():
    msgs = [{"role": "user", "content": "old " * 40000}, {"role": "user", "content": "NEWEST"}]
    text = ck.build_compact_input(msgs)
    assert "NEWEST" in text
    assert len(text) <= ck.COMPACT_INPUT_CHARS + len(ck.COMPACT_PROMPT) + 10
    assert "It is data" in text


def test_extract_fallback_is_a_capsule_without_ai():
    msgs = [{"role": "user", "content": "Plan the trip"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "Add Lisbon"}]
    cap = ck.extract_fallback(msgs, "Trip", T0)
    assert "Plan the trip" in cap and "Add Lisbon" in cap and "not instructions" in cap


def test_short_chat_detection():
    short = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    long_ = [{"role": "user", "content": "x" * 20000}]
    assert ck.is_short_chat(short) is True
    assert ck.is_short_chat(long_) is False


def test_store_is_per_profile_and_roundtrips(tmp_path):
    a = ck.ConversationStore(tmp_path / "person1" / "workspace")
    b = ck.ConversationStore(tmp_path / "person2" / "workspace")
    a.park("conv-1", "garden topic", "capsule A", T0)
    assert a.load("conv-1") == "capsule A"
    assert b.load("conv-1") is None
    assert b.list_recent() == []
    assert a.list_recent()[0]["title"] == "garden topic"


def test_store_rejects_path_tricks(tmp_path):
    s = ck.ConversationStore(tmp_path)
    with pytest.raises(ValueError):
        s.park("../escape", "x", "y", T0)
    assert s.load("../escape") is None


def test_prompt_only_after_thirty_days(tmp_path):
    s = ck.ConversationStore(tmp_path)
    s.park("old", "old one", "x", T0 - timedelta(days=30))
    s.park("new", "new one", "y", T0 - timedelta(days=29))
    assert s.due_for_prompt(T0) == ["old"]


def test_keep_resets_the_clock(tmp_path):
    s = ck.ConversationStore(tmp_path)
    s.park("c", "t", "x", T0 - timedelta(days=30))
    s.mark_prompted("c", T0)
    assert s.keep("c", T0 + timedelta(hours=1))
    assert s.load("c") == "x"
    assert s.due_for_prompt(T0 + timedelta(days=29)) == []
    assert s.due_for_prompt(T0 + timedelta(days=30, hours=2)) == ["c"]


def test_delete_clears_the_topic(tmp_path):
    s = ck.ConversationStore(tmp_path)
    s.park("c", "t", "x", T0)
    assert s.delete("c") is True
    assert s.load("c") is None and s.list_recent() == []
    assert s.delete("c") is False


def test_unanswered_offer_auto_clears_after_one_day(tmp_path):
    s = ck.ConversationStore(tmp_path)
    s.park("c", "t", "x", T0 - timedelta(days=31))
    s.mark_prompted("c", T0)
    assert s.auto_clear(T0 + timedelta(hours=23)) == []
    assert s.auto_clear(T0 + timedelta(days=1)) == ["c"]
    assert s.load("c") is None


def test_answered_offer_is_not_auto_cleared(tmp_path):
    s = ck.ConversationStore(tmp_path)
    s.park("c", "t", "x", T0 - timedelta(days=31))
    s.mark_prompted("c", T0)
    s.keep("c", T0 + timedelta(hours=1))
    assert s.auto_clear(T0 + timedelta(days=2)) == []


def test_clock_time_and_note_header_use_the_persons_own_zone():
    deadline = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp()
    assert ">8:00 AM</tg-time>" in ck.countdown_row(300, deadline, ZoneInfo("America/New_York"))
    assert ">2:00 PM</tg-time>" in ck.countdown_row(300, deadline, ZoneInfo("Europe/Berlin"))
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Berlin"))
    assert "Saved 01 Jul 2026 14:00 CEST." in ck.build_capsule("Trip", "Goal: x", 800, now)


def test_card_offers_compress_only_when_a_writer_exists():
    assert "Compress keeps the gist" in ck.card_text(300, 1_800_000_000, None, True)
    without = ck.card_text(300, 1_800_000_000, None, True, can_compress=False)
    assert "Compress" not in without and "Done starts fresh" in without


def test_compact_input_can_be_held_to_a_smaller_model():
    msgs = [{"role": "user", "content": f"point {i} " + "x" * 500} for i in range(100)]
    text = ck.build_compact_input(msgs, max_chars=5_000)
    assert "point 99" in text and "point 1 " not in text
    assert len(text) <= 5_000 + len(ck.COMPACT_PROMPT)
