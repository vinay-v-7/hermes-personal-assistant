#!/usr/bin/env python3
"""Install the optional skill packs at pinned commits, into the Claude Code skills folder.

It shows the source, commit and licence of each pack and asks before every install.
It never replaces an existing folder unless you say yes.

    python scripts/install_skills.py --list
    python scripts/install_skills.py --dry-run
    python scripts/install_skills.py [--only unslop]
"""

from __future__ import annotations

import argparse
import io
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.request import Request, urlopen

PACKS = (
    {
        "name": "unslop",
        "repo": "vinay-v-7/unslop-skill",
        "tag": "v3.0.0",
        "commit": "b81ef1734888b57bda0ab842cf498eba3b31bdae",
        "licence": "MIT",
        "required": True,
        "note": "Used by the assistant for the polish pass.",
    },
    {
        "name": "design-studio",
        "repo": "vinay-v-7/design-studio-skill",
        "tag": "v2.1.0",
        "commit": "e0ab3dc0a3f701bb3e7ad9dbcf092d565685c26b",
        "licence": "mixed: MIT, plus Apache 2.0 for vendored parts. Read LICENSE and NOTICE.md first",
        "required": False,
        "note": "Optional. For people who edit the code or design pages.",
    },
    {
        "name": "thermo-review",
        "repo": "vinay-v-7/code-review-skill",
        "tag": "v2.0.0",
        "commit": "1f5b4ea270b1458a27bd29feb0570530c2e0ee22",
        "licence": "MIT",
        "required": False,
        "note": "Optional. A code review helper for people who edit the code.",
    },
)
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


class InstallError(RuntimeError):
    pass


def skills_root() -> Path:
    return Path.home() / ".claude" / "skills"


def download(pack: dict, opener: Callable = urlopen) -> bytes:
    url = f"https://api.github.com/repos/{pack['repo']}/zipball/{pack['commit']}"
    req = Request(url, headers={"User-Agent": "hermes-personal-assistant", "Accept": "application/vnd.github+json"})
    with opener(req, timeout=60) as resp:  # noqa: S310 - pinned public repo
        return resp.read()


def safe_extract(data: bytes, dest: Path) -> Path:
    """Unpack a zip, refusing absolute paths and '..'. Return the one top folder."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for member in archive.infolist():
            name = member.filename
            parts = PurePosixPath(name).parts
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in parts:
                raise InstallError(f"unsafe path in archive: {name!r}")
            target = dest.joinpath(*parts)
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))
    tops = [p for p in dest.iterdir() if p.is_dir()]
    if len(tops) != 1 or not (tops[0] / "SKILL.md").is_file():
        raise InstallError("archive must hold one folder with a SKILL.md")
    return tops[0]


def install(pack: dict, *, root: Path, ask: Callable[[str], bool], opener: Callable = urlopen) -> str:
    if not SAFE_NAME.match(pack["name"]):
        raise InstallError("bad pack name")
    target = root / pack["name"]
    if target.exists() and not ask(f"{target} already exists. Replace it?"):
        return "kept"
    scratch = Path(tempfile.mkdtemp(prefix="skill-"))
    try:
        source = safe_extract(download(pack, opener), scratch)
        if target.exists():
            shutil.rmtree(target)
        root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
        (target / "SOURCE.txt").write_text(
            f"repo: {pack['repo']}\ntag: {pack['tag']}\ncommit: {pack['commit']}\nlicence: {pack['licence']}\n",
            encoding="utf-8",
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return "installed"


def describe(pack: dict) -> str:
    kind = "required" if pack["required"] else "optional"
    return (
        f"{pack['name']} ({kind}): {pack['repo']} at {pack['tag']} ({pack['commit'][:12]})\n"
        f"  licence: {pack['licence']}\n  {pack['note']}"
    )


def main(
    argv: list[str] | None = None,
    *,
    root: Path | None = None,
    ask: Callable[[str], bool] | None = None,
    opener: Callable = urlopen,
) -> int:
    parser = argparse.ArgumentParser(description="Install optional skill packs at pinned commits")
    parser.add_argument("--list", action="store_true", help="show the packs and stop")
    parser.add_argument("--dry-run", action="store_true", help="show what would be installed, install nothing")
    parser.add_argument("--only", choices=[p["name"] for p in PACKS])
    args = parser.parse_args(argv)
    root = root or skills_root()
    ask = ask or (lambda q: input(q + " [y/N] ").strip().lower() in ("y", "yes"))
    chosen = [p for p in PACKS if not args.only or p["name"] == args.only]
    for pack in chosen:
        print(describe(pack))
    if args.list:
        return 0
    if args.dry_run:
        print(f"dry run: nothing installed; target folder would be {root}")
        return 0
    for pack in chosen:
        if not ask(f"Install {pack['name']} into {root}?"):
            print(f"skipped {pack['name']}")
            continue
        try:
            result = install(pack, root=root, ask=ask, opener=opener)
        except InstallError as exc:
            print(f"{pack['name']}: {exc}", file=sys.stderr)
            return 1
        print(f"{pack['name']}: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
