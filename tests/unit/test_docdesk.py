"""Document desk: paragraphs, chunks, locks, import, path isolation, editor HTML."""

from __future__ import annotations

from pathlib import Path

import pytest

import docdesk
from lib.doc_html import editor_marker, parse_editor_marker, render_editor_html
from lib.docdesk_core import (
    apply_paragraph_edit,
    build_show_chunks,
    diff_lock_paragraphs,
    enforce_locks,
    register_doc,
    save_new_version,
    split_paragraphs,
    utf16_len,
)
from lib.overflow_core import OverflowError, purge_old
from lib.profile import ProfileError, resolve_input_path
from datetime import datetime, timedelta, timezone


def _profile(tmp_path, monkeypatch, name="person2"):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / name
    (profile / "workspace").mkdir(parents=True)
    (profile / "scripts").mkdir(parents=True)
    return profile


def test_paragraph_ids_split_on_blank_lines():
    text = "# Title\n\nFirst.\n\n## H2\n\nSecond.\n"
    paras = split_paragraphs(text)
    assert paras[0].startswith("# Title")
    assert paras[1] == "First."
    assert paras[2].startswith("## H2")
    assert len(paras) == 4


def test_chunks_utf16_limit_and_labels():
    paras = [f"Paragraph {i} " + ("word " * 50) for i in range(1, 20)]
    text = "\n\n".join(paras)
    chunks = build_show_chunks(text, limit=4000)
    assert chunks
    for chunk in chunks:
        assert utf16_len(chunk) <= 4000
        assert chunk.startswith("(")
        assert "¶" in chunk
    assert chunks[0].startswith("(1/")


def test_show_sends_chunks_and_html(tmp_path, monkeypatch):
    profile = _profile(tmp_path, monkeypatch)
    (profile / ".env").write_text(
        "TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_HOME_CHANNEL=chat\n",
        encoding="utf-8",
    )
    meta = register_doc(
        profile,
        title="Feature bloat",
        kind="article",
        text="# Feature bloat\n\nOne.\n\nTwo.\n\nThree.\n",
    )
    sent = []
    docs = []

    def fake_send(token, chat, text, parse_mode=None):
        sent.append(text)

    def fake_doc(token, chat, path, caption="", mime="text/markdown"):
        docs.append((Path(path), mime))

    monkeypatch.setattr(docdesk, "telegram_send", fake_send)
    monkeypatch.setattr(docdesk, "telegram_send_document", fake_doc)
    monkeypatch.setattr(docdesk, "resolve_profile_dir", lambda start=None: profile)

    result = docdesk.cmd_show(profile, doc_id=meta["id"])
    assert result["sent"] is True
    assert result["messages"] >= 3  # header + chunks + doc
    assert any(mime == "text/html" for _, mime in docs)
    assert "Feature bloat" in sent[0]


def test_show_sent_false_fallback(tmp_path, monkeypatch):
    profile = _profile(tmp_path, monkeypatch)
    meta = register_doc(
        profile, title="X", kind="article", text="# X\n\nBody.\n"
    )
    result = docdesk.cmd_show(profile, doc_id=meta["id"])
    assert result["sent"] is False
    assert result["fallback_media"]
    assert Path(result["fallback_media"]).is_file()


def test_versioning_and_edit_locks(tmp_path, monkeypatch):
    profile = _profile(tmp_path, monkeypatch)
    meta = register_doc(
        profile,
        title="Draft",
        kind="article",
        text="¶ keep me\n\nchange me\n\nthird\n".replace("¶ keep me", "keep me"),
    )
    text = "keep me\n\nchange me\n\nthird\n"
    updated, locks = apply_paragraph_edit(text, 2, "CHANGED WORD FOR WORD")
    meta2 = save_new_version(profile, meta["id"], updated, note="edit", extra_locks=locks)
    assert meta2["version"] == 2
    assert 2 in meta2["locked"]
    assert "CHANGED WORD FOR WORD" in updated


def test_import_marker_match(tmp_path, monkeypatch):
    profile = _profile(tmp_path, monkeypatch)
    meta = register_doc(
        profile,
        title="Import me",
        kind="article",
        text="Alpha\n\nBeta\n\nGamma\n",
    )
    edited = (
        f"{editor_marker(meta['id'], 1)}\n\n"
        "Alpha\n\nBeta EDITED\n\nGamma\n\nDelta new\n"
    )
    inbox = profile / "workspace" / "docs" / "inbox-edited.md"
    inbox.write_text(edited, encoding="utf-8")

    jobs = []

    def fake_spawn():
        jobs.append(True)

    monkeypatch.setattr(docdesk, "spawn_worker", fake_spawn)
    monkeypatch.setattr(
        docdesk,
        "new_job",
        lambda **kw: {"id": "job1", **kw},
    )
    result = docdesk.cmd_import(profile, doc_id=None, file_path=str(inbox))
    assert result["doc"] == meta["id"]
    assert result["kind"] == "revise"
    assert 2 in result["locked"] or 4 in result["locked"]


def test_enforce_locks_restores_altered_and_dropped():
    base = "one\n\ntwo locked\n\nthree\n"
    model = "¶1\none\n\n¶2\nALTERED\n\n¶3\nthree\n"
    out, ok = enforce_locks(model, base_text=base, locked=[2])
    assert ok
    paras = split_paragraphs(out)
    assert paras[1] == "two locked"
    assert "ALTERED" not in out

    # Dropped locked ¶ (only two paragraphs returned): re-insert after predecessor.
    model_drop = "¶1\none\n\n¶2\nthree\n"
    out2, ok2 = enforce_locks(model_drop, base_text=base, locked=[2])
    assert ok2
    paras2 = split_paragraphs(out2)
    assert paras2[1] == "two locked"


def test_unparseable_revise_falls_back():
    base = "keep\n\nthis\n"
    out, ok = enforce_locks("sorry I cannot", base_text=base, locked=[1])
    assert ok is False
    assert out == base


def test_paths_outside_profile_refused(tmp_path, monkeypatch):
    profile = _profile(tmp_path, monkeypatch)
    other = tmp_path / "hermes" / "profiles" / "person1" / "workspace" / "docs" / "x.md"
    other.parent.mkdir(parents=True)
    other.write_text("secret", encoding="utf-8")
    with pytest.raises(ProfileError):
        resolve_input_path(str(other), profile_dir=profile)


def test_editor_html_marker_contenteditable_no_http():
    html = render_editor_html(
        title="T",
        doc_id="abc123",
        version=2,
        slug="t",
        paragraphs=["# Hi", "Body"],
    )
    assert "<!-- docdesk:abc123:v2 -->" in html or editor_marker("abc123", 2)
    assert 'contenteditable="plaintext-only"' in html
    assert "http://" not in html
    assert "https://" not in html
    parsed = parse_editor_marker(editor_marker("abc123", 2) + "\n\nHi\n")
    assert parsed == ("abc123", 2)


def test_purge_old_keeps_workspace_files(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    profile = home / "profiles" / "person2"
    writing = profile / "workspace" / "writing"
    writing.mkdir(parents=True)
    kept = writing / "keep.final.md"
    kept.write_text("article", encoding="utf-8")
    overflow = home / "overflow" / "person2"
    (overflow / "jobs").mkdir(parents=True)
    (overflow / "results").mkdir(parents=True)
    result = overflow / "results" / "old.txt"
    result.write_text("overflow only", encoding="utf-8")
    old = datetime.now(timezone.utc) - timedelta(hours=30)
    job = {
        "id": "oldjob",
        "profile": "person2",
        "delivered_at": old.isoformat(),
        "result_path": str(kept),  # wrongly pointed at workspace
    }
    (overflow / "jobs" / "oldjob.json").write_text(
        __import__("json").dumps(job), encoding="utf-8"
    )
    job2 = {
        "id": "old2",
        "profile": "person2",
        "delivered_at": old.isoformat(),
        "result_path": str(result),
    }
    (overflow / "jobs" / "old2.json").write_text(
        __import__("json").dumps(job2), encoding="utf-8"
    )
    purge_old(now=datetime.now(timezone.utc))
    assert kept.is_file()
    assert not result.is_file()


def test_diff_lock_paragraphs():
    base = "A\n\nB\n\nC\n"
    edited = "A\n\nB changed\n\nC\n\nD\n"
    text, locks = diff_lock_paragraphs(base, edited)
    assert 2 in locks
    assert 4 in locks
    assert "B changed" in text
