"""Add or remove a link to a companion repo in README.md, only once that repo is public.

python scripts/link_companion.py --repo OWNER/NAME --text "What it does" [--dry-run]
python scripts/link_companion.py --remove [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

README = Path(__file__).resolve().parents[1] / "README.md"
BLOCK = re.compile(r"(<!-- companion:start -->\n).*?(<!-- companion:end -->)", re.S)
REPO_NAME = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")


def is_public(repo: str, opener=urllib.request.urlopen) -> bool:
    """Asks GitHub without signing in, so a private repo looks missing."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}", headers={"User-Agent": "link-companion"})
    try:
        with opener(req, timeout=20) as resp:
            return json.load(resp).get("private") is False
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise


def update(text: str, line: str) -> str:
    if len(BLOCK.findall(text)) != 1:
        raise ValueError("README.md needs exactly one companion block")
    return BLOCK.sub(lambda m: m.group(1) + line + m.group(2), text)


def main(argv=None, opener=urllib.request.urlopen, readme: Path = README) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo")
    ap.add_argument("--text", default="")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    line = ""
    if not a.remove:
        if not REPO_NAME.fullmatch(a.repo or ""):
            ap.error("--repo must look like OWNER/NAME")
        try:
            public = is_public(a.repo, opener)
        except OSError as exc:
            print(f"Could not check GitHub: {exc}. Nothing was changed.")
            return 1
        if not public:
            print(f"{a.repo} is not public yet. Nothing was changed.")
            return 1
        about = " ".join(a.text.split())
        name = a.repo.split("/")[1]
        line = f"Companion project: [{name}](https://github.com/{a.repo})" + (f". {about}" if about else "") + "\n"
    new = update(readme.read_text(encoding="utf-8"), line)
    if a.dry_run:
        print(line or "(link removed)")
    else:
        readme.write_text(new, encoding="utf-8", newline="\n")
        print("README.md updated. Review the change, then commit it yourself.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
