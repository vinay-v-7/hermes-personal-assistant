"""Set the Hermes config keys for each person, from assistant.toml.

Runs `hermes -p SLUG config set KEY VALUE` once per key. Safe to run twice.
Turns the context-keeper plugin on or off to match the settings.
Usage: python scripts/ops/apply_config.py [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
from lib import settings  # noqa: E402

KEEPER = "context-keeper"
DEFAULT_WORKING = 128_000
NO_MODEL = "default"  # the plugin reads this word as "the tool's own default"


def deny_globs() -> list[str]:
    """The one copy of the deny list: hermes/deny-globs.txt."""
    lines = (C.REPO / "hermes" / "deny-globs.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def stt_prompt(row: dict[str, Any]) -> str:
    """Name and interests only. No colons and no secrets."""
    words = [row.get("name", "")] + [str(w) for w in row.get("interests", [])]
    return ", ".join(w.replace(":", "").strip() for w in words if str(w).strip())


def person_pairs(row: dict[str, Any]) -> list[tuple[str, str]]:
    slug = row["slug"]
    workspace = C.profile_dir(slug) / "workspace"
    return [
        ("platforms.email.enabled", "false"),
        ("platforms.telegram.gateway_restart_notification", "false"),
        ("cron.wrap_response", "false"),
        ("timezone", row["timezone"]),
        ("gateway.message_timestamps.enabled", "true"),
        ("approvals.mode", "manual"),
        ("approvals.cron_mode", "deny"),
        # One YAML list, written as JSON (JSON is valid YAML flow style).
        ("approvals.deny", json.dumps(deny_globs())),
        ("terminal.backend", "local"),
        ("terminal.cwd", str(workspace)),
        ("stt.enabled", "true"),
        ("stt.provider", "local"),
        ("stt.language", C.general_language()),
        ("stt.echo_transcripts", "true"),
        ("stt.local.model", "turbo"),
        ("stt.local.unload_after_idle_seconds", "300"),
        ("stt.prompt", stt_prompt(row)),
    ]


def auto_budget(context: int | None) -> int:
    """The lower of 128,000 and 75% of the model's context size, when that size is known."""
    return min(DEFAULT_WORKING, context * 3 // 4) if context else DEFAULT_WORKING


def keeper_pairs() -> list[tuple[str, str]]:
    """Hermes settings for the context keeper. Used only when it is turned on."""
    row = settings.context_keeper()
    working = int(row["working_tokens"] or auto_budget(settings.brain_context()))
    pairs = [
        ("context_keeper.budgets.default.working", str(working)),
        ("context_keeper.budgets.default.parked_capsule", "1500"),
        ("context_keeper.budgets.default.compressed_capsule", "4000"),
        ("context_keeper.writer", row["writer"]),
        ("context_keeper.writer_model", row["writer_model"] or NO_MODEL),
        ("context_keeper.backup_writer", row["backup_writer"]),
        ("context_keeper.backup_model", row["backup_model"] or NO_MODEL),
        # Backstop for a long tool loop inside one turn.
        ("compression.threshold_tokens", str(working * 5 // 4)),
        ("compression.proactive_prune_tokens", str(working // 2)),
        ("compression.protect_first_n", "0"),
        ("compression.protect_last_n", "8"),
        # Hermes cuts plugin text at 10,000 characters by default. A 4,000 token note needs more.
        ("hooks.output_spill.max_chars", "24000"),
    ]
    own_models = [model for name, model in settings.note_writers(row) if name == "model" and model]
    if own_models:  # Hermes lets a plugin choose a model only with this grant
        pairs += [("plugins.entries.context-keeper.llm.allow_model_override", "true"),
                  ("plugins.entries.context-keeper.llm.allowed_models", json.dumps(own_models))]
    return pairs + side_model_pairs(row["side_models"])


def side_model_pairs(models: list[str]) -> list[tuple[str, str]]:
    """Move chat titles, the background review and compression to free OpenRouter models."""
    if not models:
        return []
    first, rest = models[0], models[1:]
    chain = json.dumps([{"provider": "openrouter", "model": model} for model in rest])
    named = "providers.openrouter-free"
    pairs = [
        (f"{named}.api", "https://openrouter.ai/api/v1"),
        (f"{named}.key_env", "OPENROUTER_API_KEY"),
        (f"{named}.default_model", first),
        (f"{named}.discover_models", "false"),
        (f"{named}.extra_body.models", json.dumps(rest)),
        # Hermes ignores fallback_chain for the review, so OpenRouter does the failover there.
        ("auxiliary.background_review.provider", "custom:openrouter-free"),
        ("auxiliary.background_review.model", first),
    ]
    for task in ("title_generation", "compression"):
        pairs += [(f"auxiliary.{task}.provider", "openrouter"), (f"auxiliary.{task}.model", first),
                  (f"auxiliary.{task}.fallback_chain", chain)]
    return pairs


def keeper_commands(hermes: str, slug: str) -> list[list[str]]:
    """Turn the plugin on or off for one person. `plugins enable` keeps their other plugins;
    writing plugins.enabled would replace the whole list."""
    base = [hermes, "-p", slug]
    if C.keeper_on():
        sets = [[*base, "config", "set", key, value] for key, value in keeper_pairs()]
        return [*sets, [*base, "plugins", "enable", KEEPER]]
    if (C.profile_dir(slug) / "plugins" / KEEPER).is_dir():
        return [[*base, "plugins", "disable", KEEPER]]
    return []


def build_commands(hermes: str) -> list[tuple[str | None, list[str]]]:
    """(slug or None for the default profile, argv). Returns labelled argv lists."""
    out: list[tuple[str | None, list[str]]] = []
    for row in C.people():
        for key, value in person_pairs(row):
            out.append((row["slug"], [hermes, "-p", row["slug"], "config", "set", key, value]))
        out += [(row["slug"], argv) for argv in keeper_commands(hermes, row["slug"])]
    out.append((None, [hermes, "config", "set", "gateway.multiplex_profiles", "true"]))
    return out


def main(argv: list[str] | None = None, runner=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    hermes = C.hermes_bin()
    kwargs = {} if runner is None else {"runner": runner}
    failures = 0
    missing = {row["slug"] for row in C.people() if not C.check_home_exists(row["slug"])}
    failures += len(missing)
    for slug, cmd in build_commands(hermes):
        if slug in missing:
            continue
        key = cmd[-2] if "config" in cmd else " ".join(cmd[-3:])
        label = f"{slug or 'default'}: {key}"
        code = C.run(cmd, dry_run=args.dry_run, **kwargs)
        if not args.dry_run:
            print(f"{'ok' if code == 0 else 'FAILED'} {label}")
        if code:
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
