#!/usr/bin/env python3
"""Document desk: show, edit, import, revise, finalize long pieces on Telegram."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from lib.clock import now_local
from lib.docdesk_core import (
    FOLLOWUP,
    adopt_file,
    apply_paragraph_edit,
    build_revise_prompt,
    build_show_chunks,
    diff_lock_paragraphs,
    final_path,
    header_line,
    list_docs,
    load_meta,
    paste_html_path,
    read_version_text,
    register_doc,
    resolve_doc_id,
    safe_resolve_for_profile,
    save_meta,
    save_new_version,
    scan_adopt_candidates,
    strip_editor_marker,
    version_path,
)
from lib.envfile import load_dotenv
from lib.overflow_core import LANE_ASK, OverflowError, new_job
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir
from lib.tgsend import telegram_send, telegram_send_document
from overflow import spawn_worker


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def prompts_dir() -> Path:
    return Path(__file__).resolve().parent / "prompts"


def read_prompt(name: str) -> str:
    path = prompts_dir() / name
    if not path.is_file():
        die(f"missing prompt: {path}")
    return path.read_text(encoding="utf-8")


def telegram_creds(profile_dir: Path) -> tuple[str | None, str | None]:
    env = load_dotenv(profile_dir / ".env")
    return env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_HOME_CHANNEL")


def cmd_list(profile_dir: Path, *, limit: int = 10) -> dict[str, Any]:
    rows = list_docs(profile_dir, limit=limit)
    return {"docs": rows, "count": len(rows)}


def cmd_show(
    profile_dir: Path,
    *,
    doc_id: str | None = None,
    version: int | None = None,
) -> dict[str, Any]:
    resolved = resolve_doc_id(profile_dir, doc_id)
    meta = load_meta(profile_dir, resolved)
    text = read_version_text(profile_dir, resolved, version)
    chunks = build_show_chunks(text)
    header = header_line(meta, text, len(chunks))
    editor = Path(meta["editor_html"]) if meta.get("editor_html") else None
    if editor is None or not editor.is_file():
        from lib.docdesk_core import write_editor_html

        editor = write_editor_html(profile_dir, meta, text)

    token, chat = telegram_creds(profile_dir)
    fallback = str(editor.resolve())
    if not token or not chat:
        return {
            "sent": False,
            "error": "missing TELEGRAM_BOT_TOKEN or TELEGRAM_HOME_CHANNEL",
            "messages": 0,
            "files": [fallback],
            "fallback_media": fallback,
            "doc": resolved,
            "version": meta.get("version"),
        }

    messages = 0
    files: list[str] = []
    try:
        telegram_send(token, chat, header)
        messages += 1
        for chunk in chunks:
            telegram_send(token, chat, chunk)
            messages += 1
        telegram_send_document(
            token,
            chat,
            editor,
            caption=f"{meta.get('title')} (editable v{meta.get('version')})",
            mime="text/html",
        )
        files.append(str(editor))
        messages += 1
    except OverflowError as exc:
        return {
            "sent": False,
            "error": str(exc),
            "messages": messages,
            "files": files,
            "fallback_media": fallback,
            "doc": resolved,
            "version": meta.get("version"),
        }
    return {
        "sent": True,
        "messages": messages,
        "files": files,
        "fallback_media": fallback,
        "doc": resolved,
        "version": meta.get("version"),
        "followup": FOLLOWUP,
    }


def _submit_revise(
    profile_dir: Path,
    meta: dict[str, Any],
    *,
    notes: str,
    edited_summary: str,
) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    text = read_version_text(profile_dir, str(meta["id"]))
    prompt = build_revise_prompt(
        current_text=text,
        locked=list(meta.get("locked") or []),
        notes=notes,
        edited_summary=edited_summary,
        template=read_prompt("revise.md"),
    )
    inbox = workspace_dir(profile_dir) / "overflow"
    inbox.mkdir(parents=True, exist_ok=True)
    prompt_path = inbox / f"revise-{meta['id']}.txt"
    prompt_path.write_text(prompt, encoding="utf-8")
    job = new_job(
        profile=profile,
        tool="claude",
        prompt=prompt,
        kind="revise",
        lane=LANE_ASK,
        meta={
            "doc_id": meta["id"],
            "format": meta.get("format"),
            "topic": meta.get("title"),
            "base_version": meta.get("version"),
        },
    )
    spawn_worker()
    return {"job": job["id"], "doc": meta["id"], "state": "queued", "kind": "revise"}


def cmd_edit(
    profile_dir: Path,
    *,
    doc_id: str,
    para: int,
    text_file: str,
) -> dict[str, Any]:
    resolved = resolve_doc_id(profile_dir, doc_id)
    path = safe_resolve_for_profile(profile_dir, text_file)
    if not path.is_file():
        die(f"text file not found: {path}")
    new_text = path.read_text(encoding="utf-8")
    current = read_version_text(profile_dir, resolved)
    updated, locks = apply_paragraph_edit(current, para, new_text)
    meta = save_new_version(
        profile_dir,
        resolved,
        updated,
        note=f"edit ¶{para}",
        extra_locks=locks,
    )
    result = _submit_revise(
        profile_dir,
        meta,
        notes="",
        edited_summary=f"¶{para} replaced word for word by the person.",
    )
    result["version"] = meta["version"]
    result["locked"] = meta.get("locked")
    return result


def cmd_import(profile_dir: Path, *, doc_id: str | None, file_path: str) -> dict[str, Any]:
    path = safe_resolve_for_profile(profile_dir, file_path)
    if not path.is_file():
        die(f"file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    cleaned, marker = strip_editor_marker(raw)
    if marker:
        marked_id, base_ver = marker
        resolved = marked_id
        meta = load_meta(profile_dir, resolved)
    else:
        resolved = resolve_doc_id(profile_dir, doc_id)
        meta = load_meta(profile_dir, resolved)
        base_ver = int(meta.get("version") or 1)

    base_path = version_path(profile_dir, resolved, base_ver)
    if not base_path.is_file():
        die(f"base version v{base_ver} missing for {resolved}")
    base_text = base_path.read_text(encoding="utf-8")
    updated, locks = diff_lock_paragraphs(base_text, cleaned)
    meta = save_new_version(
        profile_dir,
        resolved,
        updated,
        note=f"import from editor (base v{base_ver})",
        extra_locks=locks,
    )
    summary = (
        f"Imported edited file. Locked paragraphs: {', '.join(f'¶{n}' for n in locks) or 'none'}."
    )
    result = _submit_revise(
        profile_dir,
        meta,
        notes="",
        edited_summary=summary,
    )
    result["version"] = meta["version"]
    result["locked"] = meta.get("locked")
    result["marker"] = {"doc": resolved, "base_version": base_ver} if marker else None
    return result


def cmd_revise(profile_dir: Path, *, doc_id: str, notes_file: str) -> dict[str, Any]:
    resolved = resolve_doc_id(profile_dir, doc_id)
    path = safe_resolve_for_profile(profile_dir, notes_file)
    if not path.is_file():
        die(f"notes file not found: {path}")
    notes = path.read_text(encoding="utf-8")
    meta = load_meta(profile_dir, resolved)
    return _submit_revise(
        profile_dir,
        meta,
        notes=notes,
        edited_summary="(notes only; no paragraph file edit)",
    )


def cmd_finalize(profile_dir: Path, *, doc_id: str) -> dict[str, Any]:
    resolved = resolve_doc_id(profile_dir, doc_id)
    meta = load_meta(profile_dir, resolved)
    text = read_version_text(profile_dir, resolved)
    profile = resolve_profile_name(profile_dir)
    prompt_path = workspace_dir(profile_dir) / "overflow" / f"finalize-{resolved}.txt"
    prompt_path.parent.mkdir(parents=True, exist_ok=True)
    prompt_path.write_text(text, encoding="utf-8")
    job = new_job(
        profile=profile,
        tool="claude",
        prompt=text,
        kind="unslop",
        lane=LANE_ASK,
        meta={
            "doc_id": resolved,
            "format": meta.get("format"),
            "topic": meta.get("title"),
            "finalize": True,
        },
    )
    spawn_worker()
    return {
        "job": job["id"],
        "doc": resolved,
        "state": "queued",
        "kind": "unslop",
        "finalize": True,
    }


def cmd_adopt(
    profile_dir: Path,
    *,
    file_path: str | None = None,
    scan: bool = False,
    kind: str = "article",
) -> dict[str, Any]:
    adopted: list[dict[str, Any]] = []
    if scan:
        for path in scan_adopt_candidates(profile_dir):
            # Skip tiny stubs.
            if path.stat().st_size < 80:
                continue
            try:
                meta = adopt_file(profile_dir, path, kind=kind, copy=True)
                adopted.append({"id": meta["id"], "title": meta["title"], "from": str(path)})
            except OverflowError:
                continue
        return {"adopted": adopted, "count": len(adopted)}
    if not file_path:
        die("adopt needs --file or --scan")
    meta = adopt_file(profile_dir, Path(file_path), kind=kind, copy=True)
    return {"adopted": [{"id": meta["id"], "title": meta["title"]}], "count": 1}


def apply_finalize_result(
    profile_dir: Path,
    meta: dict[str, Any],
    text: str,
) -> dict[str, Any]:
    """Called from overflow deliver after unslop finalize."""
    body = (text or "").rstrip() + "\n"
    final_path(profile_dir, str(meta["id"])).write_text(body, encoding="utf-8")
    meta = load_meta(profile_dir, str(meta["id"]))
    meta["state"] = "final"
    meta["updated_at"] = now_local().isoformat(timespec="seconds")
    save_meta(profile_dir, meta)
    paste = paste_html_path(profile_dir, meta, body)
    return {"meta": meta, "paste_html": str(paste), "text": body}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Document desk for Telegram long content.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    list_p = sub.add_parser("list")
    list_p.add_argument("--limit", type=int, default=10)

    show = sub.add_parser("show")
    show.add_argument("--doc", default="latest")
    show.add_argument("--version", type=int)

    edit = sub.add_parser("edit")
    edit.add_argument("--doc", required=True)
    edit.add_argument("--para", type=int, required=True)
    edit.add_argument("--text-file", required=True)

    imp = sub.add_parser("import")
    imp.add_argument("--doc")
    imp.add_argument("--file", required=True)

    revise = sub.add_parser("revise")
    revise.add_argument("--doc", required=True)
    revise.add_argument("--notes-file", required=True)

    finalize = sub.add_parser("finalize")
    finalize.add_argument("--doc", required=True)

    adopt = sub.add_parser("adopt")
    adopt.add_argument("--file")
    adopt.add_argument("--scan", action="store_true")
    adopt.add_argument("--kind", default="article")

    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    try:
        if args.cmd == "list":
            payload = cmd_list(profile_dir, limit=args.limit)
        elif args.cmd == "show":
            payload = cmd_show(profile_dir, doc_id=args.doc, version=args.version)
        elif args.cmd == "edit":
            payload = cmd_edit(
                profile_dir, doc_id=args.doc, para=args.para, text_file=args.text_file
            )
        elif args.cmd == "import":
            payload = cmd_import(profile_dir, doc_id=args.doc, file_path=args.file)
        elif args.cmd == "revise":
            payload = cmd_revise(
                profile_dir, doc_id=args.doc, notes_file=args.notes_file
            )
        elif args.cmd == "finalize":
            payload = cmd_finalize(profile_dir, doc_id=args.doc)
        else:
            payload = cmd_adopt(
                profile_dir, file_path=args.file, scan=args.scan, kind=args.kind
            )
    except OverflowError as exc:
        die(str(exc))
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        pass
