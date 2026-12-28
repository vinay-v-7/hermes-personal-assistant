#!/usr/bin/env python3
"""Run context-keeper inside the installed Hermes: real plugin loader, gateway object, session
database and /new path, in a throwaway home with a fake Telegram bot. No network, no model.

Run it yourself after a Hermes update or a plugin change, with Hermes's own Python and with
PYTHONPATH set to the hermes-agent source folder. The tests do not run it.

    Windows:         set PYTHONPATH=<hermes-agent folder>
                     <hermes venv>\\Scripts\\python.exe scripts\\ops\\check_context_keeper.py
    macOS and Linux: PYTHONPATH=<hermes-agent folder> <hermes venv>/bin/python \\
                     scripts/ops/check_context_keeper.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OWNER = "4242"


def build_home(root: Path) -> Path:
    home = root / "hermes" / "profiles" / "smoke"
    shutil.copytree(REPO / "scripts" / "runtime", home / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / "hermes" / "plugins" / "context-keeper", home / "plugins" / "context-keeper",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (home / "workspace").mkdir()
    (home / "config.yaml").write_text(
        "timezone: America/New_York\nplugins:\n  enabled: [context-keeper]\n"
        "platforms:\n  telegram:\n    enabled: true\n", encoding="utf-8")
    (home / ".env").write_text(f"TELEGRAM_ALLOWED_USERS={OWNER}\n", encoding="utf-8")
    return home


class FakeBot:
    def __init__(self):
        self.messages = {}
        self._next = 0

    async def send_message(self, chat_id, text, **kwargs):
        self._next += 1
        self.messages[self._next] = text
        return types.SimpleNamespace(message_id=self._next)

    async def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.messages[message_id] = text

    async def delete_message(self, chat_id, message_id):
        self.messages.pop(message_id, None)


def check(label: str, ok: bool) -> None:
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        raise SystemExit(1)


async def main(home: Path) -> None:
    from hermes_cli import plugins
    from gateway.config import GatewayConfig, Platform
    from gateway.platforms.event import MessageEvent
    from gateway.run import GatewayRunner
    from gateway.session import SessionSource

    logging.basicConfig(level=logging.WARNING)
    plugins.discover_plugins(force=True)
    manager = plugins.get_plugin_manager()
    for hook in ("pre_gateway_dispatch", "post_api_request", "post_llm_call", "pre_llm_call"):
        check(f"hook registered: {hook}", plugins.has_hook(hook))
    for command in ("parked", "unpark", "meter"):
        check(f"command registered: /{command}", plugins.get_plugin_command_handler(command) is not None)
    check("button handler registered", bool(manager.get_platform_handler_factories("telegram")))
    from tools.registry import registry
    for tool in ("conversation_resume", "context_status"):
        check(f"tool registered: {tool}", registry.get_entry(tool, scope=manager.scope_key) is not None)

    keeper = next(iter(sys.modules["context_keeper_runtime"].keepers.values()))
    keeper.rules.IDLE_PARK_SECONDS = 2
    module = sys.modules[type(keeper).__module__]
    module.TICK_SEC = module.SETTLE_SEC = module.COUNTDOWN_TICK_SEC = 0.2
    module.QUIET_LIMIT_SEC = 1.0

    check("no note writer is set, so nothing leaves this computer", keeper.writers() == [])
    check("the owner is read from the profile", keeper.owners() == {OWNER})
    check("Hermes offers a model call to plugins", hasattr(keeper.llm, "acomplete"))

    runner = GatewayRunner(GatewayConfig.from_dict(
        {"platforms": {"telegram": {"enabled": True, "token": "000:smoke"}}}))
    bot = FakeBot()
    runner.adapters[Platform.TELEGRAM] = types.SimpleNamespace(
        _bot=bot, _active_sessions={}, enforces_own_access_policy=False)
    check("adapter lookup returns the Telegram adapter",
          getattr(runner._adapter_for_source(SessionSource(
              platform=Platform.TELEGRAM, chat_id=OWNER, chat_type="dm", user_id=OWNER)), "_bot", None) is bot)

    def source(user: str) -> SessionSource:
        return SessionSource(platform=Platform.TELEGRAM, chat_id=user, chat_type="dm",
                             user_id=user, user_name="smoke")

    async def inbound(user: str, text: str) -> None:
        await plugins.ainvoke_hook("pre_gateway_dispatch", event=MessageEvent(text=text, source=source(user)),
                                   gateway=runner, session_store=runner.session_store)

    await inbound("999", "let me in")
    check("a stranger creates no chat", not keeper.chats)

    owner = source(OWNER)
    key = runner._session_key_for_source(owner)
    await inbound(OWNER, "plan the Lisbon trip")
    check("the owner creates a chat", key in keeper.chats)

    entry = runner.session_store.get_or_create_session(owner)
    old_session = entry.session_id
    check("session id is found", keeper.session_id(keeper.chats[key]) == old_session)
    db = runner.session_store._db
    db.append_message(old_session, "user", "plan the Lisbon trip")
    db.append_message(old_session, "assistant", "Day 1 the old town, day 2 the coast.")
    check("transcript is readable", len(keeper.transcript(old_session)) == 2)

    plugins.invoke_hook("post_api_request", session_id=old_session, platform="telegram",
                        model="vendor/model-one:free", usage={"prompt_tokens": 14000})
    plugins.invoke_hook("post_llm_call", session_id=old_session, platform="telegram")
    await asyncio.sleep(1.2)
    if not any("11% of 128K" in t for t in bot.messages.values()):
        print("cards:", list(bot.messages.values()), "usage:", keeper.usage)
        chat = keeper.chats[key]
        print("watcher:", chat.watcher, "session:", chat.session_id, "replied:", chat.replied_at)
    check("countdown card with meter sent", any("11% of 128K" in t for t in bot.messages.values()))

    await asyncio.sleep(3.0)
    new_session = runner.session_store.peek_session_id(key)
    check("chat was parked", any(t.startswith("\U0001F4A4 Tucked away") for t in bot.messages.values()))
    check("Hermes opened a new session", bool(new_session) and new_session != old_session)
    check("the new session is empty", keeper.transcript(new_session) == [])
    check("one saved topic", len(keeper.store.list_recent()) == 1)

    topic = keeper.store.list_recent()[0]["id"]
    await inbound(OWNER, "where were we on Lisbon")
    added = plugins.invoke_hook("pre_llm_call", session_id=new_session, platform="telegram",
                                is_first_turn=True)
    check("saved topics are offered to the model", any(topic in str(a) for a in added))
    check("resume returns the note", "Lisbon" in keeper.resume_for_model(new_session, topic)["saved_note"])

    for task in list(keeper.tasks):
        task.cancel()
    await asyncio.gather(*keeper.tasks, return_exceptions=True)
    db.close()  # release the files so the temporary folder can be removed
    logging.shutdown()
    print("all checks passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ck-check-", ignore_cleanup_errors=True) as tmp:
        profile_home = build_home(Path(tmp))
        os.environ["HERMES_HOME"] = str(profile_home)
        # Otherwise Hermes builds a fresh dependency environment for the throwaway home.
        os.environ["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
        os.environ["TELEGRAM_ALLOWED_USERS"] = OWNER
        os.chdir(tmp)
        asyncio.run(main(profile_home))
