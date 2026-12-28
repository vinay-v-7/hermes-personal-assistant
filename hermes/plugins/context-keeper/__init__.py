"""context-keeper: context meter, 5-minute idle parking and saved topics for the Telegram bot.

This file only wires Keeper (keeper.py) into Hermes. There is one Keeper per profile, bound to
that profile's folder when the plugin loads, so nothing crosses between two people.
The plain rules live in <profile>/scripts/lib/context_keeper.py. Notes are written by the
writer the person chose in setup, or by a plain extract when there is none.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
import types
from pathlib import Path
from typing import Any

from .keeper import CB_PREFIX, Keeper

logger = logging.getLogger("context_keeper")

# Survives Hermes loading the plugin twice, so hooks and buttons share the same chats.
_runtime = sys.modules.setdefault("context_keeper_runtime", types.ModuleType("context_keeper_runtime"))
if not hasattr(_runtime, "keepers"):
    _runtime.keepers = {}


def load_rules(home: Path) -> Any:
    """Load this profile's copy of the pure rules by path (no sys.path changes)."""
    path = Path(home) / "scripts" / "lib" / "context_keeper.py"
    name = f"context_keeper_rules_{abs(hash(str(path)))}"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def keeper_for(home: Path) -> Keeper:
    key = str(Path(home).resolve())
    if key not in _runtime.keepers:
        _runtime.keepers[key] = Keeper(Path(home), load_rules(Path(home)))
    return _runtime.keepers[key]


def register(ctx: Any) -> None:
    from hermes_constants import get_hermes_home

    keeper = keeper_for(Path(get_hermes_home()))
    keeper.llm = getattr(ctx, "llm", None)  # used only by the "model" note writer

    async def pre_gateway_dispatch(event: Any = None, gateway: Any = None,
                                   session_store: Any = None, **_: Any) -> None:
        if gateway is None or session_store is None:
            return None
        try:
            await keeper.on_inbound(event, gateway, session_store)
        except Exception:
            logger.warning("context-keeper: inbound handling failed", exc_info=True)
        return None  # observe only: never skip or rewrite a message

    def post_api_request(**kwargs: Any) -> None:
        usage = kwargs.get("usage") or {}
        if kwargs.get("session_id") and usage.get("prompt_tokens") is not None:
            keeper.on_usage(kwargs["session_id"], usage["prompt_tokens"], kwargs.get("model") or "")

    def post_llm_call(**kwargs: Any) -> None:
        if kwargs.get("platform") == "telegram":
            keeper.on_reply(kwargs.get("session_id") or "")

    def pre_llm_call(**kwargs: Any) -> str | None:
        if kwargs.get("platform") != "telegram":
            return None
        return keeper.context_for_turn(kwargs.get("session_id") or "", bool(kwargs.get("is_first_turn")))

    def telegram_buttons(native: Any, adapter: Any) -> None:
        """Scoped to ck: so Hermes's own button flows keep working."""
        from telegram.ext import CallbackQueryHandler

        async def pressed(update: Any, context: Any = None) -> None:
            if update.callback_query is not None:
                await keeper.on_button(update.callback_query)

        native.add_handler(CallbackQueryHandler(pressed, pattern=f"^{CB_PREFIX}"))

    def resume_tool(args: dict, session_id: str = "", **_: Any) -> str:
        return json.dumps(keeper.resume_for_model(session_id, str(args.get("topic_id") or "")))

    def status_tool(args: dict, session_id: str = "", **_: Any) -> str:
        return json.dumps(keeper.status_for_model(session_id), ensure_ascii=False)

    def parked_command(raw_args: str = "") -> str:
        return keeper.parked_text()

    def unpark_command(raw_args: str = "", session_key: str = "") -> str:
        return keeper.unpark(keeper.chat_for(session_key=session_key), (raw_args or "").strip())

    def meter_command(raw_args: str = "", session_key: str = "") -> str:
        return keeper.meter_text(keeper.chat_for(session_key=session_key))

    ctx.register_hook("pre_gateway_dispatch", pre_gateway_dispatch)
    ctx.register_hook("post_api_request", post_api_request)
    ctx.register_hook("post_llm_call", post_llm_call)
    ctx.register_hook("pre_llm_call", pre_llm_call)
    ctx.register_telegram_handler(telegram_buttons)
    ctx.register_tool(
        name="conversation_resume", toolset="context_keeper", handler=resume_tool,
        schema={"name": "conversation_resume",
                "description": "Load the saved note of an earlier chat the user is referring to.",
                "parameters": {"type": "object", "required": ["topic_id"], "properties": {
                    "topic_id": {"type": "string", "description": "Id from the saved topics list."}}}})
    ctx.register_tool(
        name="context_status", toolset="context_keeper", handler=status_tool,
        schema={"name": "context_status",
                "description": ("How full this chat is, which topics are saved, and what the Done, "
                                "Compress and countdown controls do. Use when the user asks."),
                "parameters": {"type": "object", "properties": {}}})
    ctx.register_command("parked", parked_command, description="List parked topics")
    ctx.register_command("unpark", unpark_command, description="Bring a parked topic back: /unpark <id>")
    ctx.register_command("meter", meter_command, description="How full this chat's context is")
    logger.info("context-keeper registered for %s", keeper.home.name)
