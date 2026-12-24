from datetime import datetime, timedelta
from pathlib import Path

from lib.mail import TaskStore
import cleanup
import pytest
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
pytestmark = pytest.mark.usefixtures("kolkata")


def _profile(tmp_path, name="person2"):
    home = tmp_path / "hermes"
    profile = home / "profiles" / name
    (profile / "workspace" / "notes").mkdir(parents=True)
    return home, profile


def test_stale_rules_use_latest_dates(tmp_path, monkeypatch):
    home, profile = _profile(tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    store = TaskStore(profile / "workspace" / "tasks.json")
    now = datetime(2026, 11, 3, 10, 0, tzinfo=IST)
    old = (now - timedelta(days=20)).isoformat()
    future_due = (now + timedelta(days=20)).strftime("%Y-%m-%d")
    store.add_manual(title="stale", scope="personal", due="2026-10-01", when=datetime.fromisoformat(old))
    store.add_manual(
        title="due later",
        scope="personal",
        due=future_due,
        when=datetime.fromisoformat(old),
    )
    # Force created timestamps
    rows = store.list()
    for row in rows:
        row["created"] = old
    store._save(rows)
    monkeypatch.setattr(cleanup, "now_local", lambda: now)
    monkeypatch.setattr(cleanup, "resolve_profile_dir", lambda _p: profile)
    monkeypatch.setattr(cleanup, "send_message", lambda *_a, **_k: None)
    candidates = cleanup.build_candidates(profile, now)
    titles = [c["title"] for c in candidates]
    assert "stale" in titles
    assert "due later" not in titles


def test_kept_items_suppressed(tmp_path, monkeypatch):
    home, profile = _profile(tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    store = TaskStore(profile / "workspace" / "tasks.json")
    now = datetime(2026, 11, 3, 10, 0, tzinfo=IST)
    created = (now - timedelta(days=20)).isoformat()
    row = store.add_manual(title="kept one", scope="personal", due="2026-10-01")
    rows = store.list()
    rows[0]["created"] = created
    store._save(rows)
    kept = {"items": {f"task:{row['id']}": {"kept_at": now.isoformat(), "type": "task"}}}
    cleanup.save_kept(cleanup.kept_path(profile), kept)
    candidates = cleanup.build_candidates(profile, now)
    assert candidates == []


def test_apply_refuses_unknown_numbers(tmp_path, monkeypatch):
    home, profile = _profile(tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(cleanup, "resolve_profile_dir", lambda _p: profile)
    cleanup.pending_path(profile).write_text(
        '{"candidates":[{"type":"task","key":"task:1","id":"t-1","title":"A"}]}',
        encoding="utf-8",
    )
    try:
        cleanup.cmd_apply(profile, "9", None, False)
        assert False, "expected die"
    except SystemExit:
        pass


def test_other_profile_untouched(tmp_path, monkeypatch):
    home, p2 = _profile(tmp_path, "person2")
    p1 = home / "profiles" / "person1"
    (p1 / "workspace" / "notes").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(home))
    store1 = TaskStore(p1 / "workspace" / "tasks.json")
    store2 = TaskStore(p2 / "workspace" / "tasks.json")
    now = datetime(2026, 11, 3, 10, 0, tzinfo=IST)
    created = (now - timedelta(days=20)).isoformat()
    r1 = store1.add_manual(title="sam only", scope="personal", due="2026-10-01")
    r2 = store2.add_manual(title="alex only", scope="personal", due="2026-10-01")
    for store, row in ((store1, r1), (store2, r2)):
        rows = store.list()
        rows[0]["created"] = created
        store._save(rows)
    monkeypatch.setattr(cleanup, "resolve_profile_dir", lambda _p: p2)
    monkeypatch.setattr(cleanup, "send_message", lambda *_a, **_k: None)
    monkeypatch.setattr(cleanup, "now_local", lambda: now)
    cleanup.cmd_scan(p2)
    pending = cleanup.cmd_pending(p2)
    assert len(pending["candidates"]) == 1
    assert pending["candidates"][0]["title"] == "alex only"
    cleanup.cmd_apply(p2, "1", None, True)
    assert store1.list()[0]["title"] == "sam only"
    assert store2.list() == []
