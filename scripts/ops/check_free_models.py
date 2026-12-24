#!/usr/bin/env python3
"""Fail if a configured model breaks the brain policy in assistant.toml.

With no arguments it reads the repo templates and each person's live config.
Pass explicit paths to check other files.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))

from lib import settings  # noqa: E402
from lib.free_models import FREE_ONLY, check_config  # noqa: E402
from lib.profile import hermes_home  # noqa: E402


def default_paths() -> list[Path]:
    paths: list[Path] = []
    for slug in settings.slugs():
        paths.append(ROOT / "hermes" / "profiles" / slug / "config.template.yaml")
    for slug in settings.slugs():
        paths.append(hermes_home() / "profiles" / slug / "config.yaml")
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reject model IDs that break the brain policy")
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args(argv)
    try:
        policy = settings.brain_policy()
        providers = settings.brain_providers()
        paths = args.paths or default_paths()
    except settings.SettingsError as exc:
        print(exc, file=sys.stderr)
        return 2
    errors: list[str] = []
    checked = 0
    for path in paths:
        if not path.is_file():
            continue
        checked += 1
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for err in check_config(data, policy=policy, providers=providers):
            errors.append(f"{path}: {err}")
    if checked == 0:
        print("no config files found", file=sys.stderr)
        return 2
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    rule = (
        "every model ID ends :free or runs on a local endpoint"
        if policy == FREE_ONLY
        else "any model from the allowed providers"
    )
    print(f"ok: {checked} file(s), policy {policy}: {rule}; providers: {', '.join(providers)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
