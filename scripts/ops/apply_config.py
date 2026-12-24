"""Set the Hermes config keys for each person, from assistant.toml.

Runs `hermes -p SLUG config set KEY VALUE` once per key. Safe to run twice.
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


def build_commands(hermes: str) -> list[tuple[str | None, list[str]]]:
    """(slug or None for the default profile, argv). Returns labelled argv lists."""
    out: list[tuple[str | None, list[str]]] = []
    for row in C.people():
        for key, value in person_pairs(row):
            out.append((row["slug"], [hermes, "-p", row["slug"], "config", "set", key, value]))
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
        key = cmd[-2]
        label = f"{slug or 'default'}: {key}"
        code = C.run(cmd, dry_run=args.dry_run, **kwargs)
        if not args.dry_run:
            print(f"{'ok' if code == 0 else 'FAILED'} {label}")
        if code:
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
