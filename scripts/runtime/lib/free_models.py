"""Brain model guard: free models by default, a second policy for paid ones .

free_only (default): model IDs end in :free, or the provider is a local endpoint
    on localhost or 127.0.0.1.
allow_paid: any model of an allowed provider. Only the setup flow may choose it.
Both policies refuse router aliases and models with less than 64k tokens of context.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable
from urllib.parse import urlsplit
from urllib.request import urlopen


MODELS_URL = "https://openrouter.ai/api/v1/models"
MIN_CONTEXT = 65_536
FREE_SUFFIX = ":free"
FREE_ONLY = "free_only"
ALLOW_PAID = "allow_paid"
POLICIES = (FREE_ONLY, ALLOW_PAID)
# The user's providers come from settings (brain.providers). OpenRouter is the default.
DEFAULT_PROVIDERS = ("openrouter",)
LOCAL_HOSTS = ("localhost", "127.0.0.1")
ROUTER_ALIASES = {
    "openrouter/auto",
    "openrouter/free",
    "auto",
    "openrouter/free-models",
}

_MODEL_KEY = re.compile(r"(model|default_model|model_id)$", re.I)
# Speech-to-text runs locally (Whisper sizes like "turbo"), never through OpenRouter.
_NON_LLM_SECTIONS = {"stt"}
# Names a note writer such as Claude Code, not a Hermes model. note_model_refs checks this section.
_KEEPER_SECTION = "context_keeper"
# Auxiliary tasks may say this instead of a provider. Both mean the main model, checked on its own.
MAIN_MODEL_WORDS = {"auto", "main"}
# A named provider that carries OpenRouter's own failover list (extra_body.models).
ROUTED_PROVIDER = "openrouter-free"
OPENROUTER_HOST = "openrouter.ai"


class FreeModelError(ValueError):
    pass


def is_free_id(model_id: str) -> bool:
    return bool(model_id) and model_id.strip().endswith(FREE_SUFFIX)


def is_router_alias(model_id: str) -> bool:
    return model_id.strip().lower() in ROUTER_ALIASES


def check_model_id(model_id: str) -> None:
    name = (model_id or "").strip()
    if not name:
        raise FreeModelError("empty model id")
    if is_router_alias(name):
        raise FreeModelError(f"router alias is not allowed: {name}")
    if not is_free_id(name):
        raise FreeModelError(f"model is not :free: {name}")


def iter_model_ids(node: Any) -> Iterable[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if str(key) in _NON_LLM_SECTIONS or str(key) == _KEEPER_SECTION:
                continue
            if str(key) == "models" and isinstance(value, list):
                # extra_body.models: what OpenRouter tries after the first model.
                yield from (item for item in value if isinstance(item, str))
            if _MODEL_KEY.search(str(key)):
                if isinstance(value, str):
                    yield value
                elif isinstance(value, dict):
                    # Live Hermes shape: model.default / model.provider
                    default = value.get("default")
                    if isinstance(default, str):
                        yield default
                    yield from iter_model_ids(value)
                else:
                    yield from iter_model_ids(value)
            else:
                yield from iter_model_ids(value)
    elif isinstance(node, list):
        for item in node:
            yield from iter_model_ids(item)


def iter_auxiliary(data: Any) -> Iterable[dict[str, Any]]:
    """Every auxiliary task and every entry of its fallback_chain."""
    tasks = data.get("auxiliary") if isinstance(data, dict) else None
    for task in tasks.values() if isinstance(tasks, dict) else ():
        if not isinstance(task, dict):
            continue
        yield task
        chain = task.get("fallback_chain")
        yield from (item for item in chain if isinstance(item, dict)) if isinstance(chain, list) else ()


def note_model_refs(data: Any) -> Iterable[tuple[str, str]]:
    """(main provider, model) for a note writer that uses a Hermes model of its own."""
    section = data.get(_KEEPER_SECTION) if isinstance(data, dict) else None
    if not isinstance(section, dict):
        return
    model = data.get("model")
    provider = str(model.get("provider") or "") if isinstance(model, dict) else ""
    for writer, key in (("writer", "writer_model"), ("backup_writer", "backup_model")):
        if section.get(writer) == "model" and section.get(key) not in (None, "", "default"):
            yield provider, str(section[key])


def iter_providers(node: Any) -> Iterable[str]:
    """Yield provider names used by model.provider, fallback_providers, auxiliary tasks and
    providers: keys."""
    if not isinstance(node, dict):
        return
    model = node.get("model")
    if isinstance(model, dict) and isinstance(model.get("provider"), str):
        yield model["provider"]
    fallbacks = node.get("fallback_providers")
    if isinstance(fallbacks, list):
        for item in fallbacks:
            if isinstance(item, dict) and isinstance(item.get("provider"), str):
                yield item["provider"]
    for entry in iter_auxiliary(node):
        name = entry.get("provider")
        if isinstance(name, str) and name.strip() and name.strip().lower() not in MAIN_MODEL_WORDS:
            yield name
    declared = node.get("providers")
    if isinstance(declared, dict):
        for name in declared:
            yield str(name)


def iter_model_refs(data: Any) -> Iterable[tuple[str, str]]:
    """Yield (provider, model id) pairs where the config names both together."""
    if not isinstance(data, dict):
        return
    model = data.get("model")
    if isinstance(model, dict) and isinstance(model.get("provider"), str):
        for key in ("default", "model"):
            if isinstance(model.get(key), str):
                yield model["provider"], model[key]
    fallbacks = data.get("fallback_providers")
    if isinstance(fallbacks, list):
        for item in fallbacks:
            if (
                isinstance(item, dict)
                and isinstance(item.get("provider"), str)
                and isinstance(item.get("model"), str)
            ):
                yield item["provider"], item["model"]
    main = str(model.get("provider") or "") if isinstance(model, dict) else ""
    for entry in iter_auxiliary(data):
        if isinstance(entry.get("model"), str):
            name = str(entry.get("provider") or "auto").strip()
            yield (main if name.lower() in MAIN_MODEL_WORDS else name), entry["model"]
    yield from note_model_refs(data)
    declared = data.get("providers")
    if isinstance(declared, dict):
        for name, body in declared.items():
            if not isinstance(body, dict):
                continue
            if isinstance(body.get("default_model"), str):
                yield str(name), body["default_model"]
            models = body.get("models")
            if isinstance(models, dict):
                for model_id in models:
                    yield str(name), str(model_id)


def provider_key(name: str) -> str:
    key = str(name or "").strip().lower()
    return key[len("custom:"):] if key.startswith("custom:") else key


def local_providers(data: Any) -> set[str]:
    """Providers whose endpoint host is exactly localhost or 127.0.0.1."""
    found: set[str] = set()
    declared = data.get("providers") if isinstance(data, dict) else None
    if not isinstance(declared, dict):
        return found
    for name, body in declared.items():
        if not isinstance(body, dict):
            continue
        url = str(body.get("api") or body.get("base_url") or "")
        try:
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if host in LOCAL_HOSTS:
            found.add(provider_key(name))
    return found


def check_context(data: Any) -> list[str]:
    errors: list[str] = []
    declared = data.get("providers") if isinstance(data, dict) else None
    if not isinstance(declared, dict):
        return errors
    for body in declared.values():
        models = body.get("models") if isinstance(body, dict) else None
        if not isinstance(models, dict):
            continue
        for model_id, info in models.items():
            if not isinstance(info, dict) or info.get("context_length") is None:
                continue
            try:
                size = int(info["context_length"])
            except (TypeError, ValueError):
                errors.append(f"context length is not a number: {model_id}")
                continue
            if size < MIN_CONTEXT:
                errors.append(f"context is under 65536 tokens: {model_id}")
    return errors


def check_routed_provider(data: Any) -> list[str]:
    """openrouter-free must be declared, must point at OpenRouter over https, and must carry a
    real list. A list stored as text would not be read, so it would not be checked either."""
    declared = data.get("providers") if isinstance(data, dict) else None
    body = declared.get(ROUTED_PROVIDER) if isinstance(declared, dict) else None
    url = str(body.get("api") or body.get("base_url") or "") if isinstance(body, dict) else ""
    try:
        parts = urlsplit(url)
        good = parts.scheme == "https" and parts.hostname == OPENROUTER_HOST
    except ValueError:
        good = False
    errors = [] if good else [f"provider {ROUTED_PROVIDER} must point at OpenRouter"]
    extra = body.get("extra_body") if isinstance(body, dict) else None
    models = extra.get("models") if isinstance(extra, dict) else None
    if models is not None and not isinstance(models, list):
        errors.append(f"provider {ROUTED_PROVIDER}: extra_body.models must be a list")
    return errors


def check_config(
    data: Any,
    policy: str = FREE_ONLY,
    providers: Iterable[str] = DEFAULT_PROVIDERS,
) -> list[str]:
    if policy not in POLICIES:
        raise FreeModelError(f"unknown brain policy: {policy}")
    allowed = {provider_key(p) for p in providers}
    local = local_providers(data)
    errors: list[str] = []
    named = list(iter_providers(data))
    if "openrouter" in allowed and ROUTED_PROVIDER not in allowed:
        if any(provider_key(name) == ROUTED_PROVIDER for name in named):
            allowed.add(ROUTED_PROVIDER)
            errors.extend(check_routed_provider(data))
    for provider in named:
        if provider_key(provider) not in allowed:
            errors.append(f"provider is not allowed: {provider}")
    local_ids = {
        model_id.strip()
        for name, model_id in iter_model_refs(data)
        if provider_key(name) in local
    }
    for model_id in [*iter_model_ids(data), *(ref[1] for ref in note_model_refs(data))]:
        name = (model_id or "").strip()
        if not name:
            errors.append("empty model id")
        elif is_router_alias(name):
            errors.append(f"router alias is not allowed: {name}")
        elif policy == FREE_ONLY and not is_free_id(name) and name not in local_ids:
            errors.append(f"model is not :free: {name}")
    errors.extend(check_context(data))
    return errors


def is_candidate(model: dict[str, Any]) -> bool:
    model_id = str(model.get("id") or "")
    if not is_free_id(model_id):
        return False
    params = model.get("supported_parameters") or []
    if "tools" not in params:
        return False
    context = model.get("context_length") or 0
    try:
        context = int(context)
    except (TypeError, ValueError):
        return False
    return context >= MIN_CONTEXT


def filter_candidates(models: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in models if is_candidate(m)]


def fetch_models(url: str = MODELS_URL, timeout: int = 30) -> list[dict[str, Any]]:
    with urlopen(url, timeout=timeout) as resp:  # noqa: S310 - public catalog
        payload = json.loads(resp.read().decode("utf-8"))
    return list(payload.get("data") or [])
