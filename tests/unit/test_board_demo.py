"""Demo board: local only, fictional data, and the normal serve path still needs sign-in."""

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from lib import board_demo
from lib.board_server import create_server
from lib.clock import set_fixed_now

ENV_KEYS = ("HERMES_HOME", "ASSISTANT_SETTINGS", "ASSISTANT_PERSON", "ASSISTANT_DEMO")


@pytest.fixture
def demo(tmp_path, monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.setenv(key, "")  # restored by monkeypatch at teardown
    profile = board_demo.prepare(tmp_path / "demo", 2)
    yield profile
    set_fixed_now(None)


def fetch(port, host, auth=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/state", headers={"Host": host})
    if auth is not None:
        req.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, None


def start(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server.server_address[1]


def test_demo_always_binds_loopback(demo):
    server = board_demo.create_demo_server(demo, 0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


def test_demo_serves_fictional_state_without_sign_in(demo):
    server = board_demo.create_demo_server(demo, 0)
    port = start(server)
    try:
        status, state = fetch(port, "127.0.0.1")
        assert status == 200
        assert state["demo"] is True
        assert state["people"] == [{"slug": "person1", "name": "Alex"}, {"slug": "person2", "name": "Sam"}]
        assert state["timezone"] == "America/New_York"
        assert len(state["tasks"]) == 3
        assert state["lists"][0]["title"] == "Groceries"
    finally:
        server.shutdown()
        server.server_close()


def test_demo_refuses_other_host_names(demo):
    server = board_demo.create_demo_server(demo, 0)
    port = start(server)
    try:
        status, _ = fetch(port, "board.example.com")
        assert status == 403
    finally:
        server.shutdown()
        server.server_close()


def test_serve_still_requires_sign_in(demo):
    server = create_server(demo, "127.0.0.1", 0)
    port = start(server)
    try:
        status, _ = fetch(port, "127.0.0.1")
        assert status == 401
        status, _ = fetch(port, "127.0.0.1", auth="tma")
        assert status == 401  # an empty sign-in is refused, not served as demo data
    finally:
        server.shutdown()
        server.server_close()


def test_one_person_demo_has_one_person(tmp_path, monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.setenv(key, "")
    profile = board_demo.prepare(tmp_path / "one", 1)
    try:
        server = board_demo.create_demo_server(profile, 0)
        port = start(server)
        try:
            _, state = fetch(port, "127.0.0.1")
            assert [p["slug"] for p in state["people"]] == ["person1"]
            assert state["shared"][0]["assignee"] == "person1"
        finally:
            server.shutdown()
            server.server_close()
    finally:
        set_fixed_now(None)


def test_demo_command_refuses_unknown_people_count():
    import board

    with pytest.raises(SystemExit):
        board.main(["demo", "--people", "3"])
