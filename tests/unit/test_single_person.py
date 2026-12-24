"""One person only: no handoff, no shared board, and no second person anywhere in the answers."""
from __future__ import annotations

import argparse
import json
import threading
from http.client import HTTPConnection

import pytest

import board
import handoff
from lib import board_server as board_server_mod
from lib import settings, shared_store
from lib.board_server import create_server
from tests.unit.conftest import settings_text

SENTENCE = "Handoff needs a second person. Run python setup_assistant.py --section people."


@pytest.fixture
def one_person(_assistant_settings):
    text = settings_text()
    second = text.index("[[people]]", text.index("[[people]]") + 1)
    _assistant_settings.write_text(text[:second], encoding="utf-8")
    settings._cache = None
    return _assistant_settings


def test_settings_has_no_other_person(one_person):
    assert settings.slugs() == ("person1",)
    assert settings.other("person1") is None


def test_shared_store_offers_only_this_person(one_person):
    assert shared_store.people() == ("person1",)
    assert shared_store.assignees() == ("person1",)


def test_handoff_refuses_with_the_setup_sentence(one_person, capsys):
    with pytest.raises(SystemExit):
        handoff.main(["message", "--to", "person2", "--text", "hello"])
    assert SENTENCE in capsys.readouterr().err


def test_board_shared_command_refuses(one_person, tmp_path, capsys):
    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    with pytest.raises(SystemExit):
        board.cmd_shared(profile, argparse.Namespace(shared_cmd="list"))
    assert SENTENCE in capsys.readouterr().err


def test_board_server_has_no_shared_routes(one_person, tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    (profile / ".env").write_text("TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_ALLOWED_USERS=42\n", encoding="utf-8")
    monkeypatch.setattr(board_server_mod, "validate_init_data", lambda *a, **k: {"user_id": "42", "user": {"id": 42}})
    server = create_server(profile, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    try:
        conn = HTTPConnection(host, port, timeout=5)
        conn.request("GET", "/api/shared", headers={"Authorization": "tma fake"})
        resp = conn.getresponse()
        resp.read()
        conn.close()
        assert resp.status == 404
    finally:
        server.shutdown()
