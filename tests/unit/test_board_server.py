import json
import threading
from datetime import timedelta
from http.client import HTTPConnection
from pathlib import Path

import pytest

from lib.board_server import create_server
from lib.clock import now_local, use_person


def _start(profile_dir):
    server = create_server(profile_dir, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, host, port


def _req(host, port, method, path, *, headers=None, body=None):
    conn = HTTPConnection(host, port, timeout=5)
    payload = None if body is None else json.dumps(body).encode()
    hdrs = dict(headers or {})
    if payload is not None:
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=payload, headers=hdrs)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        data = json.loads(raw.decode() or "{}")
    except json.JSONDecodeError:
        data = {"raw": raw.decode(errors="replace")}
    return resp.status, dict(resp.getheaders()), data


@pytest.fixture
def board_http(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_ALLOWED_USERS=42\n",
        encoding="utf-8",
    )
    from lib import board_server as board_server_mod

    monkeypatch.setattr(
        board_server_mod,
        "validate_init_data",
        lambda *a, **k: {"user_id": "42", "user": {"id": 42}},
    )
    server, host, port = _start(profile)
    yield profile, host, port
    server.shutdown()


def test_401_without_header(board_http):
    _profile, host, port = board_http
    status, _headers, data = _req(host, port, "GET", "/api/state")
    assert status == 401
    assert "error" in data


def test_state_and_csp(board_http):
    _profile, host, port = board_http
    status, headers, data = _req(
        host,
        port,
        "GET",
        "/api/state",
        headers={"Authorization": "tma fake"},
    )
    assert status == 200
    assert data["profile"] == "person1"
    assert "tasks" in data
    csp = headers.get("Content-Security-Policy") or headers.get("content-security-policy")
    assert csp and "telegram.org" in csp


def test_past_task_rejected(board_http):
    _profile, host, port = board_http
    past = (now_local() - timedelta(days=1)).strftime("%Y-%m-%d")
    status, _h, data = _req(
        host,
        port,
        "POST",
        "/api/tasks",
        headers={"Authorization": "tma fake"},
        body={"title": "Old", "scope": "personal", "date": past, "time": "09:00"},
    )
    assert status == 400
    assert "past" in data["error"]


def test_no_event_delete_route(board_http):
    _profile, host, port = board_http
    status, _h, data = _req(
        host,
        port,
        "DELETE",
        "/api/events/personal/evt-1",
        headers={"Authorization": "tma fake"},
    )
    assert status == 405


def test_delete_task_needs_confirm(board_http):
    profile, host, port = board_http
    from lib.mail import TaskStore

    row = TaskStore(profile / "workspace" / "tasks.json").add_manual(
        title="Temp", scope="personal"
    )
    status, _h, data = _req(
        host,
        port,
        "DELETE",
        f"/api/tasks/{row['id']}",
        headers={"Authorization": "tma fake"},
    )
    assert status == 400
    assert "confirm" in data["error"]

def test_static_shell_files(board_http):
    _profile, host, port = board_http
    from lib.board_server import STATIC

    for path, (_name, ctype) in STATIC.items():
        status, headers, _data = _req(host, port, "GET", path)
        assert status == 200, path
        got = headers.get("Content-Type") or headers.get("content-type")
        assert got == ctype, path


def test_static_rejects_unknown_and_traversal(board_http):
    _profile, host, port = board_http
    for path in ("/js/nope.js", "/js/../lib/board_server.py", "/fonts/../app.js", "/js/views/../../sw.js"):
        status, _headers, _data = _req(host, port, "GET", path)
        assert status == 404, path


def test_sw_is_versioned_and_not_cached(board_http):
    _profile, host, port = board_http
    conn = HTTPConnection(host, port, timeout=5)
    conn.request("GET", "/sw.js")
    resp = conn.getresponse()
    body = resp.read().decode()
    conn.close()
    assert resp.status == 200
    assert "__BOARD_VERSION__" not in body
    assert resp.getheader("Cache-Control") == "no-cache"


def test_clientlog_accepts_message(board_http):
    _profile, host, port = board_http
    status, _h, data = _req(
        host, port, "POST", "/api/clientlog",
        headers={"Authorization": "tma x"}, body={"message": "hello"},
    )
    assert status == 200 and data.get("ok") is True


def test_atomic_write_retries_permission_error(tmp_path, monkeypatch):
    import os
    from lib import store

    real = os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("busy")
        return real(a, b)

    monkeypatch.setattr(store.os, "replace", flaky)
    store.atomic_write_json(tmp_path / "x.json", {"a": 1})
    assert calls["n"] == 3


def test_state_brief_today_stale_and_malformed(board_http):
    profile, host, port = board_http
    digest_dir = profile / "workspace" / "digest"
    digest_dir.mkdir(parents=True)
    today = now_local().date().isoformat()
    (digest_dir / "brief.json").write_text(
        json.dumps({"date": today, "greeting": "Hi", "sections": []}),
        encoding="utf-8",
    )
    status, _h, data = _req(
        host, port, "GET", "/api/state", headers={"Authorization": "tma fake"}
    )
    assert status == 200
    assert data["brief"]["date"] == today

    (digest_dir / "brief.json").write_text(
        json.dumps({"date": "2000-01-01", "greeting": "Old", "sections": []}),
        encoding="utf-8",
    )
    status, _h, data = _req(
        host, port, "GET", "/api/state", headers={"Authorization": "tma fake"}
    )
    assert status == 200
    assert data["brief"] is None

    (digest_dir / "brief.json").write_text("{not-json", encoding="utf-8")
    status, _h, data = _req(
        host, port, "GET", "/api/state", headers={"Authorization": "tma fake"}
    )
    assert status == 200
    assert data["brief"] is None


def test_brief_js_is_served(board_http):
    _profile, host, port = board_http
    status, headers, data = _req(host, port, "GET", "/js/views/brief.js")
    assert status == 200
    ctype = headers.get("Content-Type") or headers.get("content-type")
    assert ctype == "text/javascript; charset=utf-8"
    assert "renderBrief" in data.get("raw", "")


def test_brief_isolation_across_profiles(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    p1 = home / "profiles" / "person1"
    p2 = home / "profiles" / "person2"
    for profile, token, uid in (
        (p1, "tok1", "42"),
        (p2, "tok2", "99"),
    ):
        (profile / "workspace" / "digest").mkdir(parents=True)
        (profile / ".env").write_text(
            f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_ALLOWED_USERS={uid}\n",
            encoding="utf-8",
        )
    # Each brief carries its own person's date. The two dates differ for some hours every day.
    today = {}
    for slug in ("person1", "person2"):
        with use_person(slug):
            today[slug] = now_local().date().isoformat()
    (p1 / "workspace" / "digest" / "brief.json").write_text(
        json.dumps({"date": today["person1"], "greeting": "Alex", "sections": [{"key": "jobs"}]}),
        encoding="utf-8",
    )
    (p2 / "workspace" / "digest" / "brief.json").write_text(
        json.dumps(
            {
                "date": today["person2"],
                "greeting": "Sam",
                "sections": [{"key": "events"}],
            }
        ),
        encoding="utf-8",
    )
    from lib import board_server as board_server_mod

    monkeypatch.setattr(
        board_server_mod,
        "validate_init_data",
        lambda *a, **k: {"user_id": "99", "user": {"id": 99}},
    )
    server, host, port = _start(p2)
    try:
        status, _h, data = _req(
            host, port, "GET", "/api/state", headers={"Authorization": "tma fake"}
        )
        assert status == 200
        assert data["profile"] == "person2"
        assert data["brief"]["greeting"] == "Sam"
        assert data["brief"]["sections"][0]["key"] == "events"
        assert data["brief"]["greeting"] != "Alex"
    finally:
        server.shutdown()
