"""Rebuild each person's himalaya.toml from the mailbox addresses in their .env.

Prints no addresses and no passwords. The password is read at run time by
scripts/print_env.py, so it is never written to this file. The file is written
with mode 600 and replaced atomically.
Usage: python scripts/ops/repair_himalaya.py [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
from lib.envfile import load_dotenv  # noqa: E402

# account name -> (address key, password key) in the person's .env
MAILBOXES = {
    "personal": ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
    "professional": ("GMAIL_PROFESSIONAL_ADDRESS", "GMAIL_PROFESSIONAL_APP_PASSWORD"),
}
DRAFTS = "[Gmail]/Drafts"  # English Gmail; the real name is confirmed at setup


def mailboxes(env: dict[str, str]) -> list[tuple[str, str, str]]:
    found = []
    for name, (address_key, password_key) in MAILBOXES.items():
        address = env.get(address_key, "").strip()
        if address:
            if "@" not in address or any(c.isspace() or c in '"\\' for c in address):
                raise ValueError(f"{address_key} does not look like an address")
            found.append((name, address, password_key))
    return found


def build_toml(boxes: list[tuple[str, str, str]]) -> str:
    lines = [
        "# Written by scripts/ops/repair_himalaya.py from the person's .env. Do not edit by hand.",
        "# Passwords are read at run time by print_env.py and never stored here.",
        "",
    ]
    for index, (name, address, password_key) in enumerate(boxes):
        lines += [
            f"[accounts.{name}]",
            f"default = {'true' if index == 0 else 'false'}",
            f"email = {json.dumps(address)}",
            'backend.type = "imap"',
            'backend.host = "imap.gmail.com"',
            "backend.port = 993",
            'backend.encryption.type = "tls"',
            f"backend.login = {json.dumps(address)}",
            'backend.auth.type = "password"',
            f"backend.auth.cmd = {json.dumps(f'{C.python_cmd()} scripts/print_env.py {password_key}')}",
            "",
            f"[accounts.{name}.folder.alias]",
            f"drafts = {json.dumps(DRAFTS)}",
            "",
        ]
    return "\n".join(lines)


def write_private(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    if os.name != "nt":
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    status = 0
    for row in C.people():
        slug = row["slug"]
        if not C.check_home_exists(slug):
            status = 1
            continue
        env = load_dotenv(C.profile_dir(slug) / ".env")
        try:
            boxes = mailboxes(env)
        except ValueError as exc:
            print(f"{slug}: {exc}. Fix .env, then run this again.")
            status = 1
            continue
        target = C.profile_dir(slug) / "himalaya.toml"
        if not boxes:
            print(f"{slug}: no mailbox addresses in .env. Mail stays off. Run python setup_assistant.py --section mail")
            continue
        if args.dry_run:
            print(f"would write {target} with {len(boxes)} mailbox(es)")
        else:
            write_private(target, build_toml(boxes))
            print(f"{slug}: wrote {target} with {len(boxes)} mailbox(es)")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
