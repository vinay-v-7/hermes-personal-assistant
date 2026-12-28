#!/usr/bin/env python3
"""Ask-only overflow queue. Profile comes from this file's path. No --profile."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any
from datetime import datetime
from pathlib import Path

from lib import note_writer, settings
from lib.clock import now_local
from lib.cron_reminder import queue_reminder, schedule_reminder_cron
from lib.docdesk_core import (
    FOLLOWUP,
    enforce_locks,
    load_meta,
    register_doc,
    save_new_version,
)
from lib.envfile import load_dotenv
from lib.jsonutil import parse_payload
from lib.mail import (
    DRAFT_STATE_DRAFTED,
    DRAFT_STATE_READY,
    DraftStore,
    MAILBOX_PERSONAL,
    TaskStore,
    replace_draft,
    save_draft,
)
from lib.overflow_core import (
    DEFAULT_TIMEOUT_SEC,
    DELIVER_HOLD,
    LANE_ASK,
    LANE_SCRAPE,
    OVERFLOW_KINDS,
    WRITING_KINDS,
    OverflowError,
    assert_workspace,
    brief_job,
    claude_argv,
    cursor_argv,
    guard_args,
    guard_argv_length,
    job_profile_dir,
    list_jobs,
    load_allowlist,
    new_job,
    queue_position,
    read_job,
    reject_command_flags,
    run_worker,
    claude_polish_argv,
    helper_on,
    model_for,
    polish_tool,
    scrape_argv,
    stage_unslop_workspace,
    write_job,
)
from lib.profile import (
    ProfileError,
    resolve_input_path,
    resolve_profile_dir,
    resolve_profile_name,
    workspace_dir,
)
from lib.tgformat import esc
from lib.tgsend import CAPTION_LIMIT, telegram_send, telegram_send_document
from lib.topics_core import (
    FORMAT_KIND,
    PLATFORM_LABEL,
    TopicStore,
    next_slot,
    post_footer,
    render_shortlist_html,
    slot_label,
    validate_shortlist,
)

LONG_RESULT_CHARS = 3500
STAGE1_TIMEOUT_SEC = 8 * 60
STAGE2_TIMEOUT_SEC = 6 * 60
UNSLOP_MARK_START = "<<<UNSLOP>>>"
UNSLOP_MARK_END = "<<<END>>>"
# First drafts of these kinds skip unslop; finalize / polish runs unslop once.
SKIP_UNSLOP_KINDS = {"revise", "post-draft", "article", "email-draft"}
WRITING_MODE = {
    "email-draft": "email",
    "essay": "essay",
    "article": "article",
    "post-draft": "short",
    "unslop": "short",
    "revise": "short",
}


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (slug[:max_len].strip("-") or "result")


def first_paragraph(text: str) -> str:
    parts = (text or "").strip().split("\n\n")
    para = (parts[0] if parts else text).strip()
    if len(para) > 800:
        return para[:799] + "…"
    return para or "(empty overflow result)"


def result_document_path(profile_dir: Path, job: dict, text: str) -> Path:
    kind = job.get("kind") or job.get("tool") or "overflow"
    folder = "decisions" if job.get("kind") == "decision" else "research"
    dest = workspace_dir(profile_dir) / folder
    dest.mkdir(parents=True, exist_ok=True)
    day = now_local().strftime("%Y-%m-%d")
    path = dest / f"{day}-{slugify(str(kind))}-{job['id']}.md"
    path.write_text(text, encoding="utf-8")
    return path


def kind_preamble(kind: str) -> str:
    path = Path(__file__).resolve().parent / "prompts" / f"{kind}.md"
    if not path.is_file():
        die(f"missing kind template: {kind}")
    return path.read_text(encoding="utf-8")


def build_command(job: dict) -> tuple[list[str], str | None]:
    prompt = str(job.get("prompt") or "")
    if job.get("lane") == LANE_SCRAPE:
        argv = scrape_argv(job.get("model"))
        stdin_text = prompt
    elif job["tool"] == "claude":
        argv = claude_argv()
        stdin_text = prompt
    else:
        workspace = Path(job["workspace"])
        argv = cursor_argv(prompt, workspace, model=job.get("model"))
        stdin_text = None
    reject_command_flags(argv)
    return argv, stdin_text


def run_argv(
    argv: list[str],
    cwd: Path,
    timeout: int,
    label: str,
    *,
    stdin_text: str | None = None,
) -> str:
    reject_command_flags(argv)
    guard_argv_length(argv)
    try:
        result = subprocess.run(
            argv,
            cwd=cwd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("overflow hard timeout") from exc
    text = (result.stdout or "") + (("\n" + result.stderr) if result.stderr else "")
    if result.returncode != 0:
        raise OverflowError(f"{label} exited {result.returncode}: {text.strip()}")
    return text.strip()


def extract_unslop(text: str) -> str | None:
    start = text.find(UNSLOP_MARK_START)
    end = text.find(UNSLOP_MARK_END)
    if start < 0 or end < 0 or end <= start:
        return None
    body = text[start + len(UNSLOP_MARK_START) : end].strip()
    return body or None


def _draft_anchors(draft: str) -> list[str]:
    """Stable lines to locate a polished draft inside chatty Cursor stdout."""
    anchors: list[str] = []
    past_meta = False
    for line in (draft or "").splitlines():
        text = line.strip()
        if not text:
            continue
        if text == "---":
            past_meta = True
            continue
        if not past_meta and (
            text.lower().startswith("title:")
            or text.lower().startswith("author voice:")
            or text.lower().startswith("length:")
            or text.lower().startswith("citations:")
        ):
            continue
        anchors.append(text)
        if len(anchors) >= 3:
            break
    if not anchors:
        for line in (draft or "").splitlines():
            text = line.strip()
            if text:
                anchors.append(text)
                break
    return anchors


def recover_unslop(raw: str, draft: str) -> str | None:
    """If markers are missing, recover a polished draft from Cursor stdout."""
    text = raw or ""
    min_len = min(200, max(1, len(draft) // 2))

    # Prefer a fenced block that still carries draft anchors.
    anchors = _draft_anchors(draft)
    fence_chunks = re.findall(r"```(?:[^\n`]*)\n(.*?)```", text, flags=re.S)
    for chunk in reversed(fence_chunks):
        body = chunk.strip()
        if len(body) < min_len:
            continue
        if anchors and any(anchor in body for anchor in anchors):
            return body

    for anchor in anchors:
        idx = text.rfind(anchor)
        if idx < 0:
            continue
        body = text[idx:].strip()
        # Drop trailing report/meta the model appends after the draft.
        for stop in ("\n**Report**", "\n## Report", "\nNote: I'm in **Ask mode**"):
            cut = body.find(stop)
            if cut > min_len:
                body = body[:cut].strip()
        if body.startswith("```"):
            body = body.strip("`").strip()
        if len(body) >= min_len:
            return body
    return None


def identity_unslop(raw: str, draft: str) -> str | None:
    """Accept the input draft when ask-mode Unslop audited and kept the page as-is."""
    text = (raw or "").lower()
    if not draft.strip():
        return None
    signals = (
        "near-zero rewriting",
        "over-correction guard",
        "clean page",
        "no edit survived",
        "zero substantive edits",
        "leave the rest untouched",
        "nothing else was contentious",
    )
    if not any(signal in text for signal in signals):
        return None
    if "<<<unslop>>>" in text:
        return None
    return draft.strip()


def unslop_prompt_for(kind: str, *, mode: str | None = None) -> str:
    template = kind_preamble("unslop")
    resolved = (mode or "").strip() or WRITING_MODE.get(kind or "", "short")
    return template.replace("{{MODE}}", resolved)


def writing_paths(profile_dir: Path, job: dict, kind: str) -> tuple[Path, Path]:
    folder = workspace_dir(profile_dir) / "writing"
    folder.mkdir(parents=True, exist_ok=True)
    day = now_local().strftime("%Y-%m-%d")
    base = f"{day}-{slugify(kind)}-{job['id']}"
    return folder / f"{base}.draft.md", folder / f"{base}.final.md"


def email_draft_store(profile_dir: Path) -> DraftStore:
    return DraftStore(workspace_dir(profile_dir) / "email" / "drafts.json")


def himalaya_runner():
    """Himalaya runner that raises RuntimeError instead of exiting the worker."""
    import mailtool

    def run(profile_dir: Path, args: list[str], stdin: bytes | None = None) -> str:
        return mailtool.run_himalaya(profile_dir, args, stdin, fatal=False)

    return run


def persist_email_draft(profile_dir: Path, job: dict, body: str) -> dict | None:
    """Save or replace a Gmail draft after an email-draft job. Returns result info."""
    meta = dict(job.get("meta") or {})
    store = email_draft_store(profile_dir)
    run = himalaya_runner()
    draft_id = meta.get("draft_id")
    try:
        if draft_id:
            row = store.get(str(draft_id))
            if not row:
                job["email_draft_error"] = f"draft not found: {draft_id}"
                write_job(job)
                return None
            result = replace_draft(
                profile_dir,
                row,
                body,
                store=store,
                run_himalaya=run,
                state=DRAFT_STATE_DRAFTED,
            )
            if result.get("status") != "ok":
                job["email_draft_error"] = result.get("status") or "replace failed"
                write_job(job)
                return result
            job["email_draft_id"] = str(draft_id)
            write_job(job)
            return result
        result = save_draft(
            profile_dir,
            mailbox=str(meta.get("mailbox") or ""),
            to_addr=str(meta.get("to") or ""),
            subject=str(meta.get("subject") or ""),
            body=body,
            in_reply_to=meta.get("in_reply_to"),
            references=meta.get("references"),
            task_id=meta.get("task_id"),
            store=store,
            run_himalaya=run,
        )
        row = result.get("draft") or {}
        job["email_draft_id"] = row.get("id")
        write_job(job)
        return result
    except Exception as exc:  # noqa: BLE001 - surface in follow-up, do not crash worker
        job["email_draft_error"] = str(exc)
        write_job(job)
        return None


def persist_email_polish(profile_dir: Path, job: dict, body: str) -> dict | None:
    meta = dict(job.get("meta") or {})
    draft_id = meta.get("email_draft_id")
    if not draft_id:
        return None
    store = email_draft_store(profile_dir)
    row = store.get(str(draft_id))
    if not row:
        job["email_polish_failed"] = True
        job["email_draft_error"] = f"draft not found: {draft_id}"
        write_job(job)
        return None
    try:
        result = replace_draft(
            profile_dir,
            row,
            body,
            store=store,
            run_himalaya=himalaya_runner(),
            state=DRAFT_STATE_READY,
        )
    except Exception as exc:  # noqa: BLE001
        job["email_polish_failed"] = True
        job["email_draft_error"] = str(exc)
        write_job(job)
        return None
    if result.get("status") != "ok":
        job["email_polish_failed"] = True
        job["email_draft_error"] = result.get("status") or "replace failed"
        write_job(job)
        return result
    job["email_draft_id"] = str(draft_id)
    write_job(job)
    return result


def skip_unslop(job: dict) -> bool:
    kind = str(job.get("kind") or "")
    if kind in SKIP_UNSLOP_KINDS:
        return True
    return False


def run_writing_pipeline(job: dict) -> str:
    profile_dir = job_profile_dir(job)
    kind = str(job.get("kind") or "")
    scratch = workspace_dir(profile_dir) / "overflow" / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    stage1_timeout = int(os.environ.get("OVERFLOW_STAGE1_TIMEOUT_SEC", STAGE1_TIMEOUT_SEC))
    stage2_timeout = int(os.environ.get("OVERFLOW_STAGE2_TIMEOUT_SEC", STAGE2_TIMEOUT_SEC))

    if kind == "unslop":
        draft = job["prompt"]
    else:
        draft = run_argv(
            claude_argv(),
            scratch,
            stage1_timeout,
            "claude",
            stdin_text=job["prompt"],
        )
        if kind == "revise":
            meta = dict(job.get("meta") or {})
            doc_id = str(meta.get("doc_id") or "")
            if doc_id:
                doc_meta = load_meta(profile_dir, doc_id)
                base_ver = int(meta.get("base_version") or doc_meta.get("version") or 1)
                from lib.docdesk_core import version_path

                base_path = version_path(profile_dir, doc_id, base_ver)
                base_text = (
                    base_path.read_text(encoding="utf-8")
                    if base_path.is_file()
                    else draft
                )
                locked = list(doc_meta.get("locked") or [])
                enforced, ok = enforce_locks(
                    draft, base_text=base_text, locked=locked
                )
                if not ok:
                    job["stage2_error"] = "revise output unparseable; kept user version"
                    draft = base_text
                    job["revise_failed"] = True
                else:
                    draft = enforced

    draft_path, final_path = writing_paths(profile_dir, job, kind)
    draft_path.write_text(draft + "\n", encoding="utf-8")
    job["draft_path"] = str(draft_path)
    write_job(job)

    meta = dict(job.get("meta") or {})

    if skip_unslop(job):
        final_path.write_text(draft + "\n", encoding="utf-8")
        job["result_path"] = str(final_path)
        job["stage2_error"] = None
        write_job(job)
        if kind == "email-draft":
            persist_email_draft(profile_dir, job, draft)
        return draft

    tool = polish_tool()
    job["model"] = model_for("polish") if tool != "none" else None
    write_job(job)

    staged: Path | None = None
    stage2_error = None
    final = None
    email_polish = kind == "unslop" and bool(meta.get("email_draft_id"))
    prompt = unslop_prompt_for(kind, mode=meta.get("mode"))
    try:
        if tool == "none":
            raise OverflowError("polish is off")
        staged = stage_unslop_workspace(scratch, str(job["id"]), draft)
        if tool == "claude":
            raw = run_argv(
                claude_polish_argv(),
                staged,
                stage2_timeout,
                "claude",
                stdin_text=prompt,
            )
        else:
            raw = run_argv(
                cursor_argv(prompt, staged, model=model_for("polish")),
                staged,
                stage2_timeout,
                "cursor",
            )
        final = extract_unslop(raw)
        if final is None:
            final = recover_unslop(raw, draft)
        if final is None:
            final = identity_unslop(raw, draft)
        if final is None:
            snippet = re.sub(r"\s+", " ", (raw or "").strip())[:240]
            stage2_error = (
                "unslop markers missing"
                if not snippet
                else f"unslop markers missing: {snippet}"
            )
            debug = scratch / f"unslop-{job['id']}.raw.txt"
            debug.write_text(raw or "", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - deliver labelled draft on stage 2 failure
        stage2_error = str(exc)
    finally:
        if staged is not None and staged.exists():
            shutil.rmtree(staged, ignore_errors=True)

    job["stage2_error"] = stage2_error
    if final is None:
        if email_polish:
            # Leave the Gmail draft untouched; say so in the follow-up.
            job["email_polish_failed"] = True
            write_job(job)
            labelled = draft
        elif tool == "none":
            labelled = f"not polished (polish is off in settings)\n\n{draft}"
        else:
            labelled = f"unslop pass failed, unpolished draft\n\n{draft}"
        final_path.write_text(labelled + "\n", encoding="utf-8")
        job["result_path"] = str(final_path)
        write_job(job)
        return labelled

    final_path.write_text(final + "\n", encoding="utf-8")
    job["result_path"] = str(final_path)
    write_job(job)
    if email_polish:
        persist_email_polish(profile_dir, job, final)
    return final


def default_runner(job: dict) -> str:
    if job.get("kind") in WRITING_KINDS:
        return run_writing_pipeline(job)
    timeout = int(os.environ.get("OVERFLOW_TIMEOUT_SEC", DEFAULT_TIMEOUT_SEC))
    profile_dir = job_profile_dir(job)
    scratch = workspace_dir(profile_dir) / "overflow" / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    cwd = scratch if job["tool"] == "claude" or job.get("lane") == LANE_SCRAPE else Path(job["workspace"])
    argv, stdin_text = build_command(job)
    return run_argv(argv, cwd, timeout, job["tool"], stdin_text=stdin_text)


def writing_followup(job: dict) -> str:
    kind = job.get("kind")
    meta = job.get("meta") or {}
    if kind == "email-draft":
        mailbox = meta.get("mailbox") or "named"
        if job.get("email_draft_error"):
            return (
                f"Draft text is ready, but saving to your {mailbox} Drafts failed: "
                f"{job['email_draft_error']}"
            )
        return (
            f"In your {mailbox} Drafts. Edit it there or send changes here. "
            "Say 'polish' when done."
        )
    if kind == "unslop" and meta.get("email_draft_id"):
        mailbox = meta.get("mailbox") or "named"
        if job.get("email_polish_failed"):
            err = job.get("email_draft_error") or job.get("stage2_error") or "unslop failed"
            return f"Polish failed ({err}); your draft in {mailbox} Drafts is unchanged."
        return f"Polished and ready to send in your {mailbox} Drafts."
    if kind == "unslop":
        return "Unslop pass done."
    return (job.get("followup") or "").strip()


def platform_block(fmt: str) -> str:
    path = Path(__file__).resolve().parent / "prompts" / "platforms" / f"{fmt}.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def save_research_document(profile_dir: Path, job: dict, text: str) -> Path:
    folder = workspace_dir(profile_dir) / "research"
    folder.mkdir(parents=True, exist_ok=True)
    day = now_local().strftime("%Y-%m-%d")
    path = folder / f"{day}-research-{job['id']}.md"
    path.write_text(text, encoding="utf-8")
    last = folder / "LAST.md"
    last.write_text(text, encoding="utf-8")
    job["result_path"] = str(path)
    write_job(job)
    return path


def topic_store_for(profile_dir: Path) -> TopicStore:
    folder = workspace_dir(profile_dir) / "writing"
    folder.mkdir(parents=True, exist_ok=True)
    return TopicStore(folder / "topics.json")


def deliver_topics(profile_dir: Path, job: dict, text: str, token: str | None, chat: str | None) -> None:
    profile = str(job.get("profile") or "")
    items = validate_shortlist(parse_payload(text), profile)
    if not items:
        msg = f"Overflow {job['id']} (topics) returned no usable shortlist."
        if token and chat:
            telegram_send(token, chat, msg)
        else:
            out = workspace_dir(profile_dir) / "overflow" / f"{job['id']}.txt"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(msg + "\n" + (text or ""), encoding="utf-8")
        return
    topic_store_for(profile_dir).set_shortlist(items)
    html = render_shortlist_html(items)
    if token and chat:
        telegram_send(token, chat, html, parse_mode="HTML")
        return
    out = workspace_dir(profile_dir) / "writing" / "shortlist-last.html"
    out.write_text(html, encoding="utf-8")


def chain_writing_from_research(job: dict, text: str) -> dict | None:
    meta = dict(job.get("meta") or {})
    then = meta.get("then")
    if not isinstance(then, dict):
        return None
    fmt = str(then.get("format") or "").strip()
    topic = str(then.get("topic") or "").strip()
    angle = str(then.get("angle") or "").strip()
    kind = str(then.get("kind") or FORMAT_KIND.get(fmt) or "").strip()
    if not fmt or not kind or not topic:
        return None
    preamble = kind_preamble(kind)
    block = platform_block(fmt)
    prompt = (
        f"{preamble.rstrip()}\n\n"
        f"{block.rstrip()}\n\n"
        f"Topic: {topic}\n"
        f"Angle: {angle}\n\n"
        f"Research:\n{text}\n"
    )
    writing_job = new_job(
        profile=str(job["profile"]),
        tool="claude",
        prompt=prompt,
        kind=kind,
        lane=LANE_ASK,
        meta={"format": fmt, "topic": topic, "angle": angle},
    )
    spawn_worker()
    return writing_job


def schedule_posting_reminder(
    profile_dir: Path,
    profile: str,
    *,
    fmt: str,
    title: str,
    job_id: str,
) -> tuple[str, datetime]:
    when = next_slot(fmt)
    platform = PLATFORM_LABEL.get(fmt, "LinkedIn")
    task_title = f"Post on {platform}: {title}"
    TaskStore(workspace_dir(profile_dir) / "tasks.json").add_manual(
        title=task_title,
        scope=MAILBOX_PERSONAL,
        due=when.strftime("%Y-%m-%d"),
        at=when.isoformat(timespec="seconds"),
    )
    text = f"Time to post on {platform}: {title}"
    queue_reminder(profile_dir, task_title, when.isoformat(timespec="seconds"), text)
    schedule_reminder_cron(profile, when, name=f"post-{job_id}")
    return slot_label(fmt, when), when


def article_slug(job: dict, text: str) -> str:
    meta = job.get("meta") or {}
    topic = str(meta.get("topic") or "").strip()
    if topic:
        return slugify(topic)
    heading = re.search(r"^#\s+(.+)$", text or "", re.M)
    if heading:
        return slugify(heading.group(1))
    return slugify(str(job.get("kind") or "article"))


def deliver_via_docdesk(
    profile_dir: Path,
    *,
    title: str,
    kind: str,
    text: str,
    fmt: str | None = None,
    source_job: str | None = None,
    doc_id: str | None = None,
    save_version: bool = False,
) -> dict:
    """Register or update a doc and run docdesk show."""
    import docdesk

    if doc_id:
        if save_version:
            meta = save_new_version(
                profile_dir, doc_id, text or "", note=f"from job {source_job or ''}"
            )
        else:
            meta = load_meta(profile_dir, doc_id)
    else:
        meta = register_doc(
            profile_dir,
            title=title,
            kind=kind,
            text=text or "",
            fmt=fmt,
            source_job=source_job,
        )
    shown = docdesk.cmd_show(profile_dir, doc_id=str(meta["id"]))
    shown["doc_meta"] = meta
    return shown


def deliver_format_writing(
    profile_dir: Path,
    job: dict,
    text: str,
    token: str | None,
    chat: str | None,
) -> str:
    meta = dict(job.get("meta") or {})
    fmt = str(meta.get("format") or "").strip()
    topic = str(meta.get("topic") or "draft").strip() or "draft"
    follow_bits: list[str] = []
    kind = str(job.get("kind") or "article")

    if fmt in {"linkedin-post", "linkedin-article", "medium"}:
        shown = deliver_via_docdesk(
            profile_dir,
            title=topic,
            kind=kind,
            text=text or "",
            fmt=fmt,
            source_job=str(job["id"]),
            doc_id=str(meta["doc_id"]) if meta.get("doc_id") else None,
            save_version=bool(meta.get("doc_id")),
        )
        if fmt == "linkedin-post" and token and chat:
            when = next_slot(fmt)
            footer = post_footer(text or "", fmt, when)
            telegram_send(token, chat, esc(footer).strip(), parse_mode="HTML")
        follow_bits.append(FOLLOWUP)
        if shown.get("sent") is False and shown.get("fallback_media"):
            follow_bits.append(
                f'MEDIA:"{shown["fallback_media"]}"'
            )
        # Posting reminder moves to finalize; drafts only get the edit follow-up.
        return "\n".join(follow_bits)

    return writing_followup(job)


def deliver_docdesk_followup(token: str | None, chat: str | None, shown: dict) -> None:
    if not token or not chat:
        return
    bits = [FOLLOWUP]
    if shown.get("sent") is False:
        bits.insert(0, "Delivery had a problem; try the file below.")
        if shown.get("fallback_media"):
            bits.append(f'MEDIA:"{shown["fallback_media"]}"')
    telegram_send(token, chat, "\n".join(bits))


def deliver(job: dict, text: str) -> None:
    if job.get("deliver_mode") == DELIVER_HOLD:
        return

    profile_dir = job_profile_dir(job)
    kind = job.get("kind")
    writing = kind in WRITING_KINDS
    meta = dict(job.get("meta") or {})
    fmt = str(meta.get("format") or "").strip() if writing else ""

    env = load_dotenv(profile_dir / ".env")
    env.update({k: v for k, v in os.environ.items() if k.startswith("TELEGRAM_")})
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat = env.get("TELEGRAM_HOME_CHANNEL")

    if kind == "topics":
        deliver_topics(profile_dir, job, text, token, chat)
        return

    if kind == "research":
        save_research_document(profile_dir, job, text or "")
        chained = None
        if job.get("state") != "failed" and meta.get("then"):
            chained = chain_writing_from_research(job, text or "")
        title = str((meta.get("then") or {}).get("topic") or meta.get("topic") or "Research")
        meta_doc = register_doc(
            profile_dir,
            title=title,
            kind="research",
            text=text or "",
            source_job=str(job["id"]),
        )
        editor = Path(meta_doc["editor_html"]) if meta_doc.get("editor_html") else None
        if token and chat:
            telegram_send(token, chat, first_paragraph(text or ""))
            if editor and editor.is_file():
                telegram_send_document(
                    token,
                    chat,
                    editor,
                    caption=f"{title} (editable) — say show it for the full text",
                    mime="text/html",
                )
            if chained is not None:
                then = meta.get("then") or {}
                then_fmt = then.get("format") or "draft"
                telegram_send(token, chat, f"Drafting the {then_fmt} now.")
            else:
                followup = (job.get("followup") or "").strip()
                if followup:
                    telegram_send(token, chat, followup)
                telegram_send(
                    token,
                    chat,
                    f"Research saved as doc {meta_doc['id']}. Say show it for the full text.",
                )
        else:
            out = workspace_dir(profile_dir) / "overflow" / f"{job['id']}.txt"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text((text or "") + "\n", encoding="utf-8")
        job["doc_id"] = meta_doc["id"]
        write_job(job)
        return

    # Email draft / polish: Telegram preview only (already saved to Gmail Drafts).
    if kind == "email-draft" or (kind == "unslop" and meta.get("email_draft_id")):
        followup = writing_followup(job)
        if token and chat:
            body = esc(text or "")
            telegram_send(token, chat, body, parse_mode="HTML")
            if followup:
                telegram_send(token, chat, followup)
        else:
            out = workspace_dir(profile_dir) / "overflow" / f"{job['id']}.txt"
            out.parent.mkdir(parents=True, exist_ok=True)
            extra = f"\n\n{followup}" if followup else ""
            out.write_text((text or "") + extra, encoding="utf-8")
        return

    # Finalize / unslop-at-finalize for a docdesk doc.
    if kind == "unslop" and meta.get("finalize") and meta.get("doc_id"):
        import docdesk

        doc_id = str(meta["doc_id"])
        doc_meta = load_meta(profile_dir, doc_id)
        applied = docdesk.apply_finalize_result(profile_dir, doc_meta, text or "")
        shown = docdesk.cmd_show(profile_dir, doc_id=doc_id)
        paste = Path(applied["paste_html"])
        if token and chat and paste.is_file():
            telegram_send_document(
                token,
                chat,
                paste,
                caption=f"{doc_meta.get('title')} (HTML for paste)",
                mime="text/html",
            )
        fmt_final = str(doc_meta.get("format") or meta.get("format") or "").strip()
        topic = str(doc_meta.get("title") or meta.get("topic") or "draft")
        if fmt_final in {"linkedin-post", "linkedin-article", "medium"}:
            label, _ = schedule_posting_reminder(
                profile_dir,
                str(job["profile"]),
                fmt=fmt_final,
                title=topic,
                job_id=str(job["id"]),
            )
            if token and chat:
                telegram_send(token, chat, f"Final ready. Reminder set for {label}.")
        deliver_docdesk_followup(token, chat, shown)
        return

    # Revise / docdesk-linked writing job: save version and show.
    if writing and meta.get("doc_id") and kind in {"revise", "post-draft", "article", "essay"}:
        doc_id = str(meta["doc_id"])
        if job.get("revise_failed"):
            if token and chat:
                telegram_send(
                    token,
                    chat,
                    "Revise failed to parse; your edited version is still current.",
                )
        shown = deliver_via_docdesk(
            profile_dir,
            title=str(meta.get("topic") or load_meta(profile_dir, doc_id).get("title") or "Draft"),
            kind=str(kind),
            text=text or "",
            fmt=fmt or None,
            source_job=str(job["id"]),
            doc_id=doc_id,
            save_version=True,
        )
        deliver_docdesk_followup(token, chat, shown)
        return

    if writing and fmt:
        followup = deliver_format_writing(profile_dir, job, text or "", token, chat)
        if followup and token and chat:
            telegram_send(token, chat, followup)
        return

    # Generic long overflow / essay without format: register with docdesk.
    if writing or kind == "decision" or len(text or "") > LONG_RESULT_CHARS:
        title = str(meta.get("topic") or kind or "Overflow result")
        if kind == "decision" or (not writing and len(text or "") > LONG_RESULT_CHARS):
            result_document_path(profile_dir, job, text or "")
        shown = deliver_via_docdesk(
            profile_dir,
            title=title,
            kind=str(kind or "overflow"),
            text=text or "",
            fmt=fmt or None,
            source_job=str(job["id"]),
        )
        followup = writing_followup(job) if writing else (job.get("followup") or "").strip()
        if followup and token and chat:
            telegram_send(token, chat, followup)
        deliver_docdesk_followup(token, chat, shown)
        return

    followup = writing_followup(job) if writing else (job.get("followup") or "").strip()
    header = f"Overflow {job['id']} ({job['tool']}) done.\n\n"
    parse_mode = "HTML" if writing else None
    if token and chat:
        body = esc(text) if writing else text
        telegram_send(token, chat, header + body, parse_mode=parse_mode)
        if followup:
            telegram_send(token, chat, followup, parse_mode=parse_mode)
        return
    out = workspace_dir(profile_dir) / "overflow" / f"{job['id']}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    extra = f"\n\n{followup}" if followup else ""
    out.write_text(header + text + extra, encoding="utf-8")


def spawn_worker() -> None:
    detach: dict[str, Any] = {"start_new_session": True}  # macOS and Linux
    if os.name == "nt":
        detach = {
            "creationflags": (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        }
    log = workspace_dir(resolve_profile_dir(Path(__file__))) / "overflow" / "worker.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as handle:
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "worker"],
            cwd=str(Path(__file__).resolve().parent),
            stdout=handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            **detach,
        )


def cmd_submit(profile: str, args: argparse.Namespace) -> dict:
    if not helper_on():
        die("Overflow is not set up yet. Run python setup_assistant.py --section overflow.")
    profile_dir = resolve_profile_dir(Path(__file__))
    try:
        prompt_path = resolve_input_path(args.prompt_file, profile_dir=profile_dir)
    except ProfileError as exc:
        die(str(exc))
    prompt = prompt_path.read_text(encoding="utf-8")
    if args.kind and args.kind not in {"unslop", "revise"}:
        prompt = kind_preamble(args.kind).rstrip() + "\n\n" + prompt
    if args.kind in WRITING_KINDS and args.tool != "claude":
        die("writing kinds require --tool claude")
    meta = None
    if getattr(args, "meta_file", None):
        try:
            meta_path = resolve_input_path(args.meta_file, profile_dir=profile_dir)
        except ProfileError as exc:
            die(str(exc))
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            die("--meta-file must be a JSON object")
    if args.kind == "email-draft" and not meta:
        die("email-draft requires --meta-file")
    workspace = None
    if args.tool == "cursor":
        allow = load_allowlist(
            workspace_dir(profile_dir) / "overflow_allowlist.txt"
        )
        workspace = str(assert_workspace(args.workspace, allow))
    elif args.workspace:
        die("only cursor jobs take --workspace")
    job = new_job(
        profile=profile,
        tool=args.tool,
        prompt=prompt,
        workspace=workspace,
        kind=args.kind,
        followup=args.followup,
        meta=meta,
    )
    spawn_worker()
    position = queue_position(profile, job["id"])
    return {
        "id": job["id"],
        "profile": profile,
        "tool": args.tool,
        "state": "queued",
        "queue_position": position,
        "message": (
            "queued"
            if position <= 1
            else "another overflow job is running, yours is next"
        ),
    }


def compact_input_path(profile_dir: Path, raw: str) -> Path:
    """Only files inside this profile's conversations folder can be compacted."""
    root = (workspace_dir(profile_dir) / "conversations").resolve()
    path = Path(raw).resolve()
    if not path.is_relative_to(root):
        die("compact input must be inside workspace/conversations")
    if not path.is_file():
        die("compact input not found")
    return path


def cmd_compact(profile_dir: Path, args: argparse.Namespace) -> dict:
    """One attempt at a saved note, by one writer the person chose in setup. The context keeper
    calls this without being asked. Input is JSON: writer, title, messages, previous, max_tokens.
    The title travels in the file, never on the command line."""
    from lib import context_keeper as ck

    payload = json.loads(compact_input_path(profile_dir, args.input_file).read_text(encoding="utf-8"))
    row = settings.context_keeper()
    name = str(payload.get("writer") or "")
    chosen = dict(reversed(settings.note_writers(row)))
    if not row["enabled"] or name not in chosen or name not in note_writer.COMMAND_WRITERS:
        die("that note writer is not turned on in settings")
    prompt = ck.build_compact_input(payload.get("messages") or [], payload.get("previous") or None)
    body = note_writer.write(name, chosen[name], prompt, row["command"])
    if not body:
        return {"ok": False, "via": name}
    capsule = ck.build_capsule(str(payload.get("title") or "Untitled chat"), body,
                               int(payload.get("max_tokens") or ck.DEFAULT_PARKED_CAPSULE_TOKENS), now_local())
    return {"ok": True, "via": name, "capsule": capsule}


def main(argv: list[str] | None = None) -> int:
    raw = list(argv if argv is not None else sys.argv[1:])
    try:
        guard_args(raw)
    except OverflowError as exc:
        die(str(exc))

    parser = argparse.ArgumentParser(description="Ask-only overflow wrapper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    submit = sub.add_parser("submit")
    submit.add_argument("--tool", required=True, choices=("claude", "cursor"))
    submit.add_argument("--prompt-file", required=True)
    submit.add_argument("--workspace")
    submit.add_argument("--kind", choices=OVERFLOW_KINDS)
    submit.add_argument("--followup")
    submit.add_argument("--meta-file")

    status = sub.add_parser("status")
    status.add_argument("--job")
    status.add_argument("--brief", action="store_true", help="leave out prompts")

    sub.add_parser("worker")

    compact = sub.add_parser("compact")
    compact.add_argument("--input-file", required=True)

    args = parser.parse_args(raw)
    profile_dir = resolve_profile_dir(Path(__file__))
    profile = resolve_profile_name(profile_dir)

    if args.cmd == "submit":
        print(json.dumps(cmd_submit(profile, args), indent=2))
        return 0
    if args.cmd == "compact":
        # ASCII output: a Windows pipe cannot always encode emoji from the chat.
        print(json.dumps(cmd_compact(profile_dir, args)))
        return 0
    if args.cmd == "status":
        shape = brief_job if args.brief else dict
        if args.job:
            print(json.dumps(shape(read_job(profile, args.job)), indent=2))
        else:
            jobs = [shape(job) for job in list_jobs(profile)]
            print(json.dumps({"profile": profile, "jobs": jobs}, indent=2))
        return 0

    timeout = int(os.environ.get("OVERFLOW_TIMEOUT_SEC", DEFAULT_TIMEOUT_SEC))
    run_worker(default_runner, deliver=deliver, timeout_sec=timeout)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OverflowError as exc:
        die(str(exc))
