"""Drives the context-keeper plugin with a fake gateway and a fake Telegram bot. No network,
no model and no real program.

The fake gateway stands for Hermes. scripts/ops/check_context_keeper.py checks the same
calls against the installed Hermes.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import importlib.util
import os
import shutil
import sys
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "hermes" / "plugins" / "context-keeper"
OWNER = "42"


def _load_keeper_module():
    spec = importlib.util.spec_from_file_location("ck_keeper_under_test", PLUGIN / "keeper.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


keeper_mod = _load_keeper_module()


class FakeBot:
    def __init__(self):
        self.messages: dict[str, str] = {}
        self.sent: list[str] = []
        self.deleted: list[str] = []
        self.fail = False
        self.reject_html = False
        self._next = 100

    async def send_message(self, chat_id, text, **kwargs):
        if self.reject_html and kwargs.get("parse_mode"):
            raise RuntimeError("can't parse entities")
        if self.fail:
            raise RuntimeError("telegram down")
        assert kwargs["disable_notification"] is True
        self._next += 1
        self.messages[str(self._next)] = text
        self.sent.append(text)
        return types.SimpleNamespace(message_id=self._next)

    async def edit_message_text(self, chat_id, message_id, text, **kwargs):
        if str(message_id) not in self.messages:
            raise RuntimeError("no such message")
        self.messages[str(message_id)] = text

    async def delete_message(self, chat_id, message_id):
        self.messages.pop(str(message_id), None)
        self.deleted.append(str(message_id))


class FakeStore:
    """Stands for Hermes's SessionStore: one live session per key, rows per session."""

    def __init__(self):
        self.ids: dict[str, str] = {}
        self.rows: dict[str, list[dict]] = {}
        self._n = 0
        self._db = types.SimpleNamespace(get_messages=lambda sid: self.rows.get(sid, []))

    def new_session(self, key):
        self._n += 1
        self.ids[key] = f"s{self._n}"
        return self.ids[key]

    def peek_session_id(self, key):
        return self.ids.get(key)

    def say(self, key, user, reply="ok"):
        sid = self.ids.get(key) or self.new_session(key)
        self.rows.setdefault(sid, []).extend(
            [{"role": "user", "content": user}, {"role": "assistant", "content": reply}])
        return sid


class FakeGateway:
    def __init__(self, store, bot):
        self.store = store
        self.adapter = types.SimpleNamespace(_bot=bot, _active_sessions={})
        self.running: set[str] = set()
        self.resets: list[str] = []
        self.reset_delay = 0.0

    def _is_user_authorized_for_source(self, source):
        return source.user_id == OWNER

    def _session_key_for_source(self, source):
        return f"dm:{source.chat_id}"

    def _is_session_running(self, key):
        return key in self.running

    def _adapter_for_source(self, source):
        return self.adapter

    def _async_profile_scope_for_source(self, source):
        return contextlib.nullcontext()  # supports ``async with``

    async def _handle_reset_command(self, event):
        # Real resets await cleanup before the new session exists.
        await asyncio.sleep(self.reset_delay)
        key = self._session_key_for_source(event.source)
        self.resets.append(key)
        self.store.new_session(key)
        return "reset"


def source(user=OWNER, chat=OWNER, kind="dm"):
    return types.SimpleNamespace(platform=types.SimpleNamespace(value="telegram"), chat_type=kind,
                                 chat_id=chat, user_id=user, thread_id=None, profile=None)


def event(src, text="hi"):
    command = text[1:].split()[0] if text.startswith("/") else None
    return types.SimpleNamespace(source=src, text=text, get_command=lambda: command)


@pytest.fixture
def fast(monkeypatch):
    for name, value in (("TICK_SEC", 0.01), ("SETTLE_SEC", 0.01), ("QUIET_LIMIT_SEC", 0.03),
                        ("COUNTDOWN_TICK_SEC", 0.01)):
        monkeypatch.setattr(keeper_mod, name, value)
    fake_event = types.ModuleType("gateway.platforms.event")
    fake_event.MessageEvent = lambda text, source: types.SimpleNamespace(text=text, source=source)
    for name in ("gateway", "gateway.platforms"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "gateway.platforms.event", fake_event)


def make_profile(tmp_path: Path, name: str, monkeypatch, idle=30):
    home = tmp_path / "profiles" / name
    shutil.copytree(REPO / "scripts" / "runtime", home / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (home / "workspace").mkdir()
    spec = importlib.util.spec_from_file_location(f"ck_rules_{name}_{tmp_path.name}",
                                                  home / "scripts" / "lib" / "context_keeper.py")
    rules = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = rules
    spec.loader.exec_module(rules)
    monkeypatch.setattr(rules, "IDLE_PARK_SECONDS", idle)

    keeper = keeper_mod.Keeper(home, rules)
    (home / ".env").write_text(f"OTHER=1\nTELEGRAM_ALLOWED_USERS={OWNER}\n", encoding="utf-8")
    keeper.config = lambda: {"timezone": "America/New_York",
                             "context_keeper": {"writer": "claude", "writer_model": "default",
                                                "budgets": {"default": {"working": 1000}}}}
    keeper.markup = lambda rows: rows

    async def write_note(chat, messages, title, previous, max_tokens):
        return "claude", f"# {title}\nhdr\n\nGoal: Written note about {title}\n"

    keeper.write_note = write_note
    return keeper


@pytest.fixture
def world(tmp_path, monkeypatch, fast):
    keeper = make_profile(tmp_path, "person2", monkeypatch)
    store, bot = FakeStore(), FakeBot()
    return keeper, FakeGateway(store, bot), store, bot


async def settle(seconds):
    """Give something that must NOT happen the time to happen."""
    await asyncio.sleep(seconds)


async def until(condition, seconds=10.0):
    """Wait for something that must happen. Slow computers get the time they need."""
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.01)


async def card_up(keeper):
    await until(lambda: "dm:42" in keeper.chats and keeper.chats["dm:42"].card_id)
    return keeper.chats["dm:42"]


async def go_quiet(keeper):
    """Wait for the card, then act as if the quiet time has passed."""
    chat = await card_up(keeper)
    chat.idle_since -= 1000
    return chat


async def stop(keeper):
    for task in list(keeper.tasks):
        task.cancel()
    await asyncio.gather(*keeper.tasks, return_exceptions=True)


def run(coro):
    return asyncio.run(coro)


async def turn(keeper, gateway, store, text, reply="ok", src=None, tokens=None):
    """One user message and the bot's reply, the way the gateway would do it."""
    src = src or source()
    await keeper.on_inbound(event(src, text), gateway, store)
    sid = store.say(gateway._session_key_for_source(src), text, reply)
    if tokens:
        keeper.on_usage(sid, tokens, "vendor/model-one:free")  # usage arrives before the reply ends
    keeper.on_reply(sid)
    return sid


# ---------- parking ----------

def test_quiet_chat_is_parked_and_really_reset(world):
    keeper, gateway, store, bot = world
    gateway.reset_delay = 0.05  # a slow reset must not be cut short

    async def go():
        for point in ("which week is best", "what does it cost"):
            store.say("dm:42", point)
        await turn(keeper, gateway, store, "plan the Lisbon trip")
        await card_up(keeper)
        assert any("tuck this chat away" in text for text in bot.messages.values()), "countdown card"
        await go_quiet(keeper)
        await until(lambda: any("Tucked away: Written note about" in text for text in bot.messages.values()))
        assert gateway.resets == ["dm:42"]
        item = keeper.store.list_recent()[0]
        assert keeper.store.load(item["id"]).count("Written note") == 1
        assert item["parked_at"].endswith(("-05:00", "-04:00")), "saved in the person's own zone"
        await stop(keeper)

    run(go())


def test_a_very_short_chat_keeps_the_plain_extract_and_calls_no_writer(world):
    keeper, gateway, store, bot = world

    async def never(*args):
        raise AssertionError("a short chat needs no writer")

    keeper.write_note = never

    async def go():
        await turn(keeper, gateway, store, "buy milk")
        await go_quiet(keeper)
        await until(lambda: gateway.resets)
        await until(lambda: len(keeper.tasks) <= 1)  # only the hourly sweep is left
        assert "buy milk" in keeper.store.load(keeper.store.list_recent()[0]["id"])
        await stop(keeper)

    run(go())


# ---------- safety ----------

def test_strangers_and_groups_are_ignored(world):
    keeper, gateway, store, bot = world

    async def go():
        await keeper.on_inbound(event(source(user="666", chat="666")), gateway, store)
        await keeper.on_inbound(event(source(kind="group", chat="-5")), gateway, store)
        assert keeper.chats == {} and keeper.tasks == set()

    run(go())


def test_only_the_owner_can_press_buttons(world):
    keeper, gateway, store, bot = world
    keeper.store.park("a1", "secret", "note", datetime.now(timezone.utc))
    answers = []

    async def answer(text=None):
        answers.append(text)

    query = types.SimpleNamespace(
        data="ck:del:a1", from_user=types.SimpleNamespace(id=666), answer=answer,
        message=types.SimpleNamespace(message_id=1, chat_id=42))
    run(keeper.on_button(query))
    assert answers == ["Not for you."] and keeper.store.load("a1")


def test_offer_that_was_not_delivered_does_not_start_the_one_day_clock(world):
    keeper, gateway, store, bot = world
    old = datetime.now(timezone.utc) - timedelta(days=31)
    keeper.store.park("a1", "old topic", "note", old)

    async def go():
        await turn(keeper, gateway, store, "hello")
        bot.fail = True
        await keeper.sweep()
        await keeper.sweep(datetime.now(timezone.utc) + timedelta(days=3))
        assert keeper.store.load("a1"), "never shown, so never deleted"
        bot.fail = False
        await keeper.sweep()
        assert any("Still need" in text for text in bot.sent)
        await keeper.sweep(datetime.now(timezone.utc) + timedelta(days=2))
        assert keeper.store.load("a1") is None
        await stop(keeper)

    run(go())


def test_two_profiles_never_see_each_other(tmp_path, monkeypatch, fast):
    one = make_profile(tmp_path, "person1", monkeypatch)
    two = make_profile(tmp_path, "person2", monkeypatch)
    one.store.park("a1", "garden topic", "a note", datetime.now(timezone.utc))
    assert two.store.list_recent() == [] and two.store.load("a1") is None
    assert "garden" not in two.parked_text()


def test_owner_comes_from_the_profile_env_and_only_in_their_own_chat(world):
    keeper, gateway, store, bot = world
    assert keeper.owners() == {OWNER}
    keeper.store.park("a1", "secret", "note", datetime.now(timezone.utc))
    answers = []

    async def answer(text=None):
        answers.append(text)

    async def edit_message_text(text):
        answers.append(text)

    def press(chat_id):
        run(keeper.on_button(types.SimpleNamespace(
            data="ck:del:a1", from_user=types.SimpleNamespace(id=42), answer=answer,
            edit_message_text=edit_message_text, message=types.SimpleNamespace(message_id=1, chat_id=chat_id))))

    press(-5)
    assert answers == ["Not for you."] and keeper.store.load("a1")
    press(42)
    assert keeper.store.load("a1") is None
    (keeper.home / ".env").write_text("TELEGRAM_ALLOWED_USERS=*\n", encoding="utf-8")
    assert keeper.owners() == set(), "a wildcard gives nobody the buttons"


def test_leftover_writer_inputs_are_removed_at_start(world):
    keeper, *_ = world
    folder = keeper.store.root
    folder.mkdir(parents=True, exist_ok=True)
    old, new = folder / "compact-old.json", folder / "compact-new.json"
    for path in (old, new):
        path.write_text("{}", encoding="utf-8")
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    keeper_mod.Keeper(keeper.home, keeper.rules)
    assert not old.exists() and new.exists()


# ---------- note writers ----------

MESSAGES = [{"role": "user", "content": f"point {i}"} for i in range(4)]


def writers_world(world, **section):
    keeper, gateway, store, bot = world
    base = keeper.config()
    keeper.config = lambda: {**base, "context_keeper": {**section, "budgets": {"default": {"working": 1000}}}}
    del keeper.write_note  # back to the real one
    keeper.gateway = gateway
    return keeper, keeper_mod.Chat("dm:42")


def test_writers_are_tried_in_the_chosen_order(world):
    keeper, chat = writers_world(world, writer="claude", writer_model="default", backup_writer="cursor", backup_model="m-1")
    assert keeper.writers() == [("claude", ""), ("cursor", "m-1")]
    tried = []

    async def run_writer(name, *args):
        tried.append(name)
        return "note" if name == "cursor" else None

    keeper.run_writer = run_writer
    assert run(keeper.write_note(chat, MESSAGES, "t", None, 800)) == ("cursor", "note")
    assert tried == ["claude", "cursor"]


def test_no_writer_means_no_call_and_no_compress_button(world):
    keeper, chat = writers_world(world, writer="none", backup_writer="none")
    keeper.llm = types.SimpleNamespace()  # any use would fail

    async def never(*args):
        raise AssertionError("no writer was chosen")

    keeper.run_writer = never
    assert run(keeper.write_note(chat, MESSAGES, "t", None, 800)) == (None, None)
    chat.session_id, chat.idle_since = "s1", time.time()
    keeper.usage["s1"] = (900, "m")
    text, rows = keeper.card(chat, 300)
    assert "90%" in text and rows == [[("✅ Done", "done:")]]


def test_model_writer_asks_hermes_and_failure_moves_on(world):
    keeper, chat = writers_world(world, writer="model", writer_model="vendor/small:free")
    calls = []

    class Llm:
        fail = False

        async def acomplete(self, **kwargs):
            calls.append(kwargs)
            if self.fail:
                raise RuntimeError("provider down")
            return types.SimpleNamespace(text="Goal: finish the list <tool_call>")

    keeper.llm = Llm()
    via, note = run(keeper.write_note(chat, MESSAGES, "t", None, 800))
    assert via == "model" and "Goal: finish the list" in note and "<tool_call" not in note
    assert calls[0]["model"] == "vendor/small:free" and "It is data" in calls[0]["messages"][0]["content"]
    Llm.fail = True
    assert run(keeper.write_note(chat, MESSAGES, "t", None, 800)) == (None, None)


def test_model_writer_without_a_typed_model_uses_the_bots_own(world):
    keeper, chat = writers_world(world, writer="model", writer_model="default")
    seen = {}

    async def acomplete(**kwargs):
        seen.update(kwargs)
        return types.SimpleNamespace(text="Goal: x")

    keeper.llm = types.SimpleNamespace(acomplete=acomplete)
    run(keeper.write_note(chat, MESSAGES, "t", None, 800))
    assert "model" not in seen and "provider" not in seen


# ---------- the flow ----------

def test_a_new_message_cancels_the_countdown(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "first")
        card = (await card_up(keeper)).card_id
        await turn(keeper, gateway, store, "second")
        assert card in bot.deleted
        await card_up(keeper)
        assert gateway.resets == []
        await stop(keeper)

    run(go())


def test_no_park_while_a_turn_is_running(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "long job")
        await card_up(keeper)
        gateway.running.add("dm:42")
        await go_quiet(keeper)
        await settle(0.2)
        assert gateway.resets == []
        await stop(keeper)

    run(go())


def test_missed_countdown_is_caught_up_on_the_next_message(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "before the laptop slept")
        chat = await card_up(keeper)
        await stop(keeper)  # restart: the timer is gone, the state file remains
        chat.idle_since -= 1000
        keeper.save_state()
        restarted = keeper_mod.Keeper(keeper.home, keeper.rules)
        restarted.config, restarted.markup, restarted.write_note = keeper.config, keeper.markup, keeper.write_note
        await restarted.on_inbound(event(source(), "next day"), gateway, store)
        assert gateway.resets == ["dm:42"]
        assert restarted.store.list_recent()[0]["title"]
        await stop(restarted)

    run(go())


def test_new_command_clears_the_card_without_parking(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "something")
        await card_up(keeper)
        await keeper.on_inbound(event(source(), "/new"), gateway, store)
        await settle(0.2)
        assert gateway.resets == [] and keeper.store.list_recent() == [] and bot.messages == {}
        await stop(keeper)

    run(go())


def test_done_clears_and_keeps_nothing(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "remind me about the invoice")
        chat = await card_up(keeper)
        await keeper.done(chat)
        assert gateway.resets == ["dm:42"] and keeper.store.list_recent() == []
        assert any(text.startswith("✅ Closed") for text in bot.messages.values())
        await stop(keeper)

    run(go())


def test_compress_button_appears_near_the_limit_and_carries_the_note(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "draft the roadmap", tokens=800)  # 80% of the test budget
        chat = await card_up(keeper)
        text, rows = keeper.card(chat, 300)
        assert "80%" in text and ("🗜 Compress", "zip:") in rows[0]
        await keeper.compress(chat)
        assert gateway.resets == ["dm:42"]
        await keeper.on_inbound(event(source(), "carry on"), gateway, store)
        added = keeper.context_for_turn(store.peek_session_id("dm:42"), is_first_turn=True)
        assert "Written note about" in added
        assert keeper.context_for_turn(store.peek_session_id("dm:42"), is_first_turn=False) is None
        await stop(keeper)

    run(go())


def test_compress_changes_nothing_when_both_writers_fail(world):
    keeper, gateway, store, bot = world

    async def failing(*args):
        return None, None

    keeper.write_note = failing

    async def go():
        await turn(keeper, gateway, store, "keep me")
        await keeper.compress(await card_up(keeper))
        await until(lambda: any("Couldn't compress" in text for text in bot.messages.values()))
        assert gateway.resets == []
        await stop(keeper)

    run(go())


def test_resumed_topic_is_listed_loaded_and_re_parked_in_place(world):
    keeper, gateway, store, bot = world
    keeper.store.park("a1", "Lisbon trip", "# Lisbon trip\nhdr\n\nGoal: Lisbon\n", datetime.now(timezone.utc))

    async def go():
        await keeper.on_inbound(event(source(), "where were we on Lisbon"), gateway, store)
        sid = store.new_session("dm:42")
        listing = keeper.context_for_turn(sid, is_first_turn=True)
        assert "a1: Lisbon trip" in listing and "Goal: Lisbon" not in listing
        assert "Goal: Lisbon" in keeper.resume_for_model(sid, "a1")["saved_note"]
        store.say("dm:42", "where were we on Lisbon")
        keeper.on_reply(sid)
        await go_quiet(keeper)
        await until(lambda: gateway.resets)
        assert [i["id"] for i in keeper.store.list_recent()] == ["a1"]
        await stop(keeper)

    run(go())


def test_commands_leave_the_countdown_alone(world):
    keeper, gateway, store, bot = world

    async def go():
        await turn(keeper, gateway, store, "something")
        card = (await card_up(keeper)).card_id
        await keeper.on_inbound(event(source(), "/meter"), gateway, store)
        assert keeper.chats["dm:42"].card_id == card
        await stop(keeper)

    run(go())


def test_card_falls_back_to_plain_words_if_telegram_refuses_the_timer(world):
    keeper, gateway, store, bot = world
    bot.reject_html = True

    async def go():
        await turn(keeper, gateway, store, "hello")
        await card_up(keeper)
        card = list(bot.messages.values())[0]
        assert "I tuck this chat away in 1 min" in card and "<" not in card
        await stop(keeper)

    run(go())


def test_background_calls_after_the_reply_do_not_move_the_meter(world):
    keeper, gateway, store, bot = world

    async def go():
        await keeper.on_inbound(event(source(), "hi"), gateway, store)
        sid = store.say("dm:42", "hi")
        keeper.on_usage(sid, 100, "m")
        keeper.on_reply(sid)
        keeper.on_usage(sid, 900, "m")  # the review replaying the chat
        assert keeper.usage[sid][0] == 100
        keeper.chats["dm:42"].pending_id = "a1"
        assert keeper.context_for_turn(sid, is_first_turn=False) is None
        assert keeper.chats["dm:42"].pending_id == "a1", "kept for the person's next message"
        await stop(keeper)

    run(go())


# ---------- wiring into Hermes ----------

def test_register_adds_hooks_tools_commands_and_buttons(tmp_path, monkeypatch, fast):
    home = make_profile(tmp_path, "person1", monkeypatch).home
    constants = types.ModuleType("hermes_constants")
    constants.get_hermes_home = lambda: str(home)
    monkeypatch.setitem(sys.modules, "hermes_constants", constants)
    monkeypatch.delitem(sys.modules, "context_keeper_runtime", raising=False)
    spec = importlib.util.spec_from_file_location("ck_plugin_under_test", PLUGIN / "__init__.py",
                                                  submodule_search_locations=[str(PLUGIN)])
    plugin = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, plugin)
    spec.loader.exec_module(plugin)

    hooks, tools, commands, buttons = {}, {}, {}, []
    ctx = types.SimpleNamespace(
        llm="host model", register_hook=hooks.__setitem__, register_telegram_handler=buttons.append,
        register_tool=lambda name, handler, **kw: tools.__setitem__(name, handler),
        register_command=lambda name, handler, **kw: commands.__setitem__(name, handler))
    plugin.register(ctx)

    declared = (PLUGIN / "plugin.yaml").read_text(encoding="utf-8")
    assert set(hooks) == {"pre_gateway_dispatch", "post_api_request", "post_llm_call", "pre_llm_call"}
    assert set(tools) == {"conversation_resume", "context_status"}
    assert all(name in declared for name in [*hooks, *tools])
    assert set(commands) == {"parked", "unpark", "meter"} and len(buttons) == 1
    keeper = plugin.keeper_for(home)
    assert keeper.llm == "host model" and keeper.home == home
    assert commands["parked"]() == "Nothing parked."
    assert "saved_topics" in tools["context_status"]({})
    assert run(hooks["pre_gateway_dispatch"](event=None)) is None
