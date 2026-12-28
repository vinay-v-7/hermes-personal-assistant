"""Copy skills, plugins, runtime code and per-person files into each Hermes profile.

Copy only. Never touches .env, memory, cron or config.yaml.
Usage: python scripts/ops/sync.py [--dry-run]
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

HANDOFF = "handoff"  # the handoff skill needs two people
PY_CALL = re.compile(r"(?<![\w./-])python(?= (?:\.\./)?scripts/)")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc")


def rewrite_python(text: str) -> str:
    """Skills call `python ../scripts/X.py`. Point that at the shared venv instead."""
    return PY_CALL.sub(C.python_cmd(), text)


def _act(dry: bool, text: str, action) -> None:
    print(("would " if dry else "") + text)
    if not dry:
        action()


def copy_skills(profile: Path, count: int, dry: bool) -> None:
    source = C.REPO / "hermes" / "skills"
    for skill in sorted(p for p in source.iterdir() if p.is_dir()):
        if skill.name == HANDOFF and count < 2:
            print(f"skip {skill.name} (needs two people)")
            continue
        target = profile / "skills" / skill.name

        def install(skill=skill, target=target):
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(skill, target, ignore=IGNORE)
            for md in target.rglob("*.md"):
                md.write_text(rewrite_python(md.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")

        _act(dry, f"copy skill {skill.name}", install)


def copy_plugins(profile: Path, dry: bool) -> None:
    """The context keeper is the only plugin. It is copied only when it is turned on in settings."""
    if not C.keeper_on():
        return
    for plugin in sorted(p for p in (C.REPO / "hermes" / "plugins").iterdir() if p.is_dir()):
        target = profile / "plugins" / plugin.name

        def install(plugin=plugin, target=target):
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(plugin, target, ignore=IGNORE)

        _act(dry, f"copy plugin {plugin.name}", install)


def copy_runtime(dest: Path, dry: bool) -> None:
    def install():
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(C.RUNTIME, dest, ignore=IGNORE)

    _act(dry, f"copy runtime code to {dest}", install)


def copy_person_files(slug: str, profile: Path, dry: bool) -> bool:
    """Per-person files that setup wrote into assistant/profiles/<slug>/. Returns False if SOUL.md is missing."""
    source = C.assistant_dir() / "profiles" / slug
    ok = True
    soul = source / "SOUL.md"
    if soul.is_file():
        _act(dry, f"install SOUL.md for {slug}", lambda: shutil.copyfile(soul, profile / "SOUL.md"))
    else:
        print(f"no SOUL.md for {slug} in {source}. Run python setup_assistant.py --section voice")
        ok = False
    pairs = [
        ("digest-topics.md", profile / "workspace" / "digest" / "topics.md"),
        ("writing-topics.md", profile / "workspace" / "writing" / "topics-profile.md"),
    ]
    for name, target in pairs:
        src = source / name
        if src.is_file():
            _act(dry, f"install {name} for {slug}", lambda s=src, t=target: (t.parent.mkdir(parents=True, exist_ok=True), shutil.copyfile(s, t)))
    seed = profile / "himalaya.toml"
    example = C.REPO / "hermes" / "himalaya" / "himalaya.toml.example"
    if not seed.exists():
        _act(dry, f"seed himalaya.toml for {slug} from the example", lambda: shutil.copyfile(example, seed))
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    dry = args.dry_run
    people = C.people()
    status = 0
    for row in people:
        slug = row["slug"]
        if not C.check_home_exists(slug):
            status = 1
            continue
        profile = C.profile_dir(slug)
        print(f"== {slug}")
        copy_skills(profile, len(people), dry)
        copy_plugins(profile, dry)
        copy_runtime(profile / "scripts", dry)
        copy_runtime(profile / "workspace" / "scripts", dry)
        if not dry:
            (profile / "workspace").mkdir(parents=True, exist_ok=True)
        if not copy_person_files(slug, profile, dry):
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
