"""Document desk: versioned pieces with locked paragraphs and Telegram delivery."""

from __future__ import annotations

import difflib
import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .clock import now_local
from .doc_html import (
    editor_marker,
    parse_editor_marker,
    render_editor_html,
)
from .overflow_core import OverflowError
from .profile import ProfileError, resolve_input_path, workspace_dir
from .topics_core import count_words, md_to_html

CHUNK_UTF16_LIMIT = 4000
FOLLOWUP = (
    "Reply `¶N: new text`, send back the edited file, or tell me what to change. "
    "Say `finalize` when it is ready."
)


def utf16_len(text: str) -> int:
    return len((text or "").encode("utf-16-le")) // 2


def slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (slug[:max_len].strip("-") or "doc")


def split_paragraphs(text: str) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    return paras or [""]


def join_paragraphs(paras: list[str]) -> str:
    return "\n\n".join(p.strip() for p in paras if p is not None).strip() + "\n"


def number_paragraphs(paras: list[str]) -> str:
    lines = []
    for index, para in enumerate(paras, start=1):
        lines.append(f"¶{index}\n{para.strip()}")
    return "\n\n".join(lines) + "\n"


def parse_numbered_paragraphs(text: str) -> list[str] | None:
    """Parse model output with ¶N / ¶+ markers. None if unparseable."""
    raw = (text or "").strip()
    if not raw:
        return None
    # Strip optional leading prose before the first marker.
    first = re.search(r"¶(\d+|\+)", raw)
    if not first:
        return None
    raw = raw[first.start() :]
    parts = re.split(r"(?=¶(?:\d+|\+)\b)", raw)
    paras: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        match = re.match(r"¶(\d+|\+)\s*\n?(.*)", part, re.S)
        if not match:
            return None
        body = match.group(2).strip()
        if body:
            paras.append(body)
    return paras or None


def docs_root(profile_dir: Path) -> Path:
    path = workspace_dir(profile_dir) / "docs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def doc_dir(profile_dir: Path, doc_id: str) -> Path:
    path = docs_root(profile_dir) / doc_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def meta_path(profile_dir: Path, doc_id: str) -> Path:
    return doc_dir(profile_dir, doc_id) / "meta.json"


def version_path(profile_dir: Path, doc_id: str, version: int) -> Path:
    return doc_dir(profile_dir, doc_id) / f"v{version}.md"


def final_path(profile_dir: Path, doc_id: str) -> Path:
    return doc_dir(profile_dir, doc_id) / "final.md"


def load_meta(profile_dir: Path, doc_id: str) -> dict[str, Any]:
    path = meta_path(profile_dir, doc_id)
    if not path.is_file():
        raise OverflowError(f"unknown doc: {doc_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_meta(profile_dir: Path, meta: dict[str, Any]) -> None:
    path = meta_path(profile_dir, str(meta["id"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_version_text(profile_dir: Path, doc_id: str, version: int | None = None) -> str:
    meta = load_meta(profile_dir, doc_id)
    ver = int(version if version is not None else meta.get("version") or 1)
    if meta.get("state") == "final" and version is None and final_path(profile_dir, doc_id).is_file():
        return final_path(profile_dir, doc_id).read_text(encoding="utf-8")
    path = version_path(profile_dir, doc_id, ver)
    if not path.is_file():
        raise OverflowError(f"missing version v{ver} for {doc_id}")
    return path.read_text(encoding="utf-8")


def new_doc_id() -> str:
    return uuid.uuid4().hex[:10]


def register_doc(
    profile_dir: Path,
    *,
    title: str,
    kind: str,
    text: str,
    fmt: str | None = None,
    source_job: str | None = None,
    doc_id: str | None = None,
) -> dict[str, Any]:
    doc_id = doc_id or new_doc_id()
    folder = doc_dir(profile_dir, doc_id)
    slug = slugify(title or kind or "doc")
    body = (text or "").rstrip() + "\n"
    version_path(profile_dir, doc_id, 1).write_text(body, encoding="utf-8")
    now = now_local().isoformat(timespec="seconds")
    meta: dict[str, Any] = {
        "id": doc_id,
        "title": title or kind or "Untitled",
        "kind": kind,
        "format": fmt,
        "source_job": source_job,
        "state": "draft",
        "version": 1,
        "slug": slug,
        "locked": [],
        "created_at": now,
        "updated_at": now,
        "versions": [{"n": 1, "at": now, "note": "created"}],
    }
    save_meta(profile_dir, meta)
    write_editor_html(profile_dir, meta, body)
    return meta


def write_editor_html(profile_dir: Path, meta: dict[str, Any], text: str) -> Path:
    paras = split_paragraphs(text)
    html = render_editor_html(
        title=str(meta.get("title") or "Draft"),
        doc_id=str(meta["id"]),
        version=int(meta.get("version") or 1),
        slug=str(meta.get("slug") or "doc"),
        paragraphs=paras,
        state=str(meta.get("state") or "draft"),
    )
    name = f"{meta.get('slug') or 'doc'}-v{meta.get('version') or 1}.html"
    path = doc_dir(profile_dir, str(meta["id"])) / name
    path.write_text(html, encoding="utf-8")
    meta["editor_html"] = str(path)
    save_meta(profile_dir, meta)
    return path


def save_new_version(
    profile_dir: Path,
    doc_id: str,
    text: str,
    *,
    note: str = "",
    extra_locks: list[int] | None = None,
) -> dict[str, Any]:
    meta = load_meta(profile_dir, doc_id)
    next_ver = int(meta.get("version") or 1) + 1
    body = (text or "").rstrip() + "\n"
    version_path(profile_dir, doc_id, next_ver).write_text(body, encoding="utf-8")
    locked = sorted(set(int(x) for x in (meta.get("locked") or []) + (extra_locks or [])))
    now = now_local().isoformat(timespec="seconds")
    meta["version"] = next_ver
    meta["locked"] = locked
    meta["updated_at"] = now
    meta["state"] = "draft"
    versions = list(meta.get("versions") or [])
    versions.append({"n": next_ver, "at": now, "note": note})
    meta["versions"] = versions
    save_meta(profile_dir, meta)
    write_editor_html(profile_dir, meta, body)
    return meta


def list_docs(profile_dir: Path, *, limit: int = 10) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    root = docs_root(profile_dir)
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        meta_file = folder / "meta.json"
        if not meta_file.is_file():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        rows.append(
            {
                "id": meta.get("id"),
                "title": meta.get("title"),
                "kind": meta.get("kind"),
                "version": meta.get("version"),
                "state": meta.get("state"),
                "updated_at": meta.get("updated_at"),
                "format": meta.get("format"),
            }
        )
    rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return rows[: max(1, limit)]


def resolve_doc_id(profile_dir: Path, doc_id: str | None) -> str:
    if doc_id and doc_id != "latest":
        load_meta(profile_dir, doc_id)
        return doc_id
    rows = list_docs(profile_dir, limit=1)
    if not rows:
        raise OverflowError("no documents yet")
    return str(rows[0]["id"])


def build_show_chunks(text: str, *, limit: int = CHUNK_UTF16_LIMIT) -> list[str]:
    """Numbered chunks with ¶ labels, each at most *limit* UTF-16 units."""
    paras = split_paragraphs(text)
    labelled = [f"¶{i}\n{p}" for i, p in enumerate(paras, start=1)]
    # First pass: pack paragraphs, leave room for "(i/n)\n\n" prefix (~12 units).
    packed: list[str] = []
    current = ""
    prefix_budget = 16
    for labelled_para in labelled:
        piece = labelled_para if not current else current + "\n\n" + labelled_para
        if utf16_len(piece) + prefix_budget <= limit:
            current = piece
            continue
        if current:
            packed.append(current)
            current = ""
        if utf16_len(labelled_para) + prefix_budget <= limit:
            current = labelled_para
            continue
        # Hard-split an oversized paragraph on UTF-16 boundaries.
        start = 0
        raw = labelled_para
        while start < len(raw):
            end = start + 1
            while end <= len(raw) and utf16_len(raw[start:end]) + prefix_budget <= limit:
                end += 1
            end = max(start + 1, end - 1)
            packed.append(raw[start:end])
            start = end
        current = ""
    if current:
        packed.append(current)
    total = len(packed) or 1
    return [f"({i}/{total})\n\n{chunk}" for i, chunk in enumerate(packed or [""], start=1)]


def header_line(meta: dict[str, Any], text: str, parts: int) -> str:
    words = count_words(text)
    return (
        f"{meta.get('title') or 'Untitled'} · v{meta.get('version')} · "
        f"{meta.get('state') or 'draft'} · {words} words · {parts} parts"
    )


def apply_paragraph_edit(text: str, para_n: int, new_text: str) -> tuple[str, list[int]]:
    paras = split_paragraphs(text)
    if para_n < 1 or para_n > len(paras):
        raise OverflowError(f"paragraph ¶{para_n} out of range (1..{len(paras)})")
    paras[para_n - 1] = (new_text or "").strip()
    return join_paragraphs(paras), [para_n]


def diff_lock_paragraphs(base: str, edited: str) -> tuple[str, list[int]]:
    base_paras = split_paragraphs(base)
    edit_paras = split_paragraphs(edited)
    matcher = difflib.SequenceMatcher(a=base_paras, b=edit_paras)
    locked: list[int] = []
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in {"replace", "insert"}:
            for j in range(j1, j2):
                locked.append(j + 1)
        # equal / delete: no new locks from deleted base paras
    return join_paragraphs(edit_paras), sorted(set(locked))


def enforce_locks(
    model_text: str,
    *,
    base_text: str,
    locked: list[int],
) -> tuple[str, bool]:
    """Overwrite locked ¶ with the person's exact text. Returns (text, ok)."""
    base_paras = split_paragraphs(base_text)
    locked_set = {int(n) for n in locked if int(n) >= 1}
    parsed = parse_numbered_paragraphs(model_text)
    if parsed is None:
        if locked_set:
            return base_text, False
        plain = split_paragraphs(model_text)
        return join_paragraphs(plain if any(plain) else base_paras), True

    result = list(parsed)
    for n in sorted(locked_set):
        if n < 1 or n > len(base_paras):
            continue
        wanted = base_paras[n - 1]
        if n <= len(result):
            result[n - 1] = wanted
            continue
        # Dropped: re-insert after its predecessor.
        insert_at = min(n - 1, len(result))
        result.insert(insert_at, wanted)
    return join_paragraphs(result), True


def build_revise_prompt(
    *,
    current_text: str,
    locked: list[int],
    notes: str,
    edited_summary: str,
    template: str,
) -> str:
    paras = split_paragraphs(current_text)
    locked_set = {int(n) for n in locked}
    marked_parts: list[str] = []
    for i, para in enumerate(paras, start=1):
        flag = " [LOCKED — keep word for word]" if i in locked_set else ""
        marked_parts.append(f"¶{i}{flag}\n{para}")
    marked = "\n\n".join(marked_parts)
    return (
        f"{template.rstrip()}\n\n"
        f"## Current version\n\n{marked}\n\n"
        f"## Person's notes\n\n{(notes or '(none)').strip()}\n\n"
        f"## What they edited\n\n{(edited_summary or '(none)').strip()}\n\n"
        "Return the full revised piece with ¶N markers on every paragraph. "
        "Use ¶+ for any new paragraph. Locked paragraphs must reappear unchanged.\n"
    )


def find_docs_for_job(profile_dir: Path, job_id: str) -> list[dict[str, Any]]:
    matches = []
    for row in list_docs(profile_dir, limit=200):
        meta = load_meta(profile_dir, str(row["id"]))
        if meta.get("source_job") == job_id:
            matches.append(meta)
    return matches


def adopt_file(
    profile_dir: Path,
    path: Path,
    *,
    title: str | None = None,
    kind: str = "article",
    copy: bool = True,
) -> dict[str, Any]:
    resolved = resolve_input_path(path, profile_dir=profile_dir)
    if not resolved.is_file():
        raise OverflowError(f"file not found: {resolved}")
    text = resolved.read_text(encoding="utf-8")
    name = title or resolved.stem
    meta = register_doc(
        profile_dir,
        title=name,
        kind=kind,
        text=text,
        source_job=None,
    )
    if copy:
        dest = doc_dir(profile_dir, str(meta["id"])) / f"adopted-{resolved.name}"
        dest.write_text(text, encoding="utf-8")
    return meta


def scan_adopt_candidates(profile_dir: Path) -> list[Path]:
    """Find stranded writing/research markdown under this profile workspace."""
    root = workspace_dir(profile_dir)
    candidates: list[Path] = []
    patterns = [
        root / "writing",
        root / "research",
        root / "workspace" / "writing",
        root / "workspace" / "research",
    ]
    for folder in patterns:
        if not folder.is_dir():
            continue
        for path in folder.rglob("*.md"):
            if path.name in {"LAST.md", "topics-profile.md"}:
                continue
            if "docs" in path.parts:
                continue
            candidates.append(path)
    # Deduplicate by resolved path.
    seen: set[Path] = set()
    out: list[Path] = []
    for path in candidates:
        key = path.resolve()
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def paste_html_path(profile_dir: Path, meta: dict[str, Any], text: str) -> Path:
    """Paste-ready HTML via existing md_to_html (for finalize)."""
    name = f"{meta.get('slug') or 'doc'}-final.html"
    path = doc_dir(profile_dir, str(meta["id"])) / name
    path.write_text(md_to_html(text or ""), encoding="utf-8")
    return path


def strip_editor_marker(text: str) -> tuple[str, tuple[str, int] | None]:
    marker = parse_editor_marker(text or "")
    cleaned = MARKER_LINE_RE.sub("", text or "", count=1).lstrip("\n")
    return cleaned, marker


MARKER_LINE_RE = re.compile(r"^<!--\s*docdesk:[^>]+-->\s*\n?", re.M)


def safe_resolve_for_profile(profile_dir: Path, raw: str | Path) -> Path:
    try:
        return resolve_input_path(raw, profile_dir=profile_dir)
    except ProfileError as exc:
        raise OverflowError(str(exc)) from exc
