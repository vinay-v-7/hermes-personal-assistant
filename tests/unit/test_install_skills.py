"""Install script with a fake network. Nothing is downloaded and no real folder is touched."""

import importlib.util
import io
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("install_skills", ROOT / "scripts" / "install_skills.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)


def make_zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in entries.items():
            zf.writestr(name, text)
    return buf.getvalue()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_for(data: bytes):
    def opener(req, timeout=None):
        return FakeResponse(data)
    return opener


GOOD = make_zip({"owner-repo-abc/SKILL.md": "# Skill\n", "owner-repo-abc/references/a.md": "A\n"})
PACK = inst.PACKS[0]


def test_installs_one_folder_with_source_record(tmp_path):
    root = tmp_path / "skills"
    result = inst.install(PACK, root=root, ask=lambda q: True, opener=opener_for(GOOD))
    assert result == "installed"
    assert (root / "unslop" / "SKILL.md").is_file()
    assert (root / "unslop" / "references" / "a.md").is_file()
    source = (root / "unslop" / "SOURCE.txt").read_text(encoding="utf-8")
    assert PACK["commit"] in source and "licence: MIT" in source


@pytest.mark.parametrize("bad", ["../evil.md", "/abs/evil.md", "C:/evil.md", "owner/../../evil.md"])
def test_unsafe_archive_paths_are_refused(tmp_path, bad):
    data = make_zip({"owner-repo-abc/SKILL.md": "# Skill\n", bad: "x"})
    with pytest.raises(inst.InstallError, match="unsafe path"):
        inst.install(PACK, root=tmp_path / "skills", ask=lambda q: True, opener=opener_for(data))
    assert not (tmp_path / "evil.md").exists()


def test_archive_without_skill_md_is_refused(tmp_path):
    data = make_zip({"owner-repo-abc/README.md": "x"})
    with pytest.raises(inst.InstallError, match="SKILL.md"):
        inst.install(PACK, root=tmp_path / "skills", ask=lambda q: True, opener=opener_for(data))


def test_existing_folder_is_kept_when_the_person_says_no(tmp_path):
    root = tmp_path / "skills"
    (root / "unslop").mkdir(parents=True)
    (root / "unslop" / "mine.txt").write_text("keep", encoding="utf-8")
    asked = []
    result = inst.install(PACK, root=root, ask=lambda q: asked.append(q) or False, opener=opener_for(GOOD))
    assert result == "kept"
    assert asked and "already exists" in asked[0]
    assert (root / "unslop" / "mine.txt").read_text(encoding="utf-8") == "keep"


def test_existing_folder_is_replaced_only_after_a_yes(tmp_path):
    root = tmp_path / "skills"
    (root / "unslop").mkdir(parents=True)
    (root / "unslop" / "old.txt").write_text("old", encoding="utf-8")
    assert inst.install(PACK, root=root, ask=lambda q: True, opener=opener_for(GOOD)) == "installed"
    assert not (root / "unslop" / "old.txt").exists()
    assert (root / "unslop" / "SKILL.md").is_file()


def test_dry_run_downloads_nothing(tmp_path, capsys):
    def boom(req, timeout=None):
        raise AssertionError("no network in a dry run")

    code = inst.main(["--dry-run"], root=tmp_path / "skills", ask=lambda q: True, opener=boom)
    assert code == 0
    assert not (tmp_path / "skills").exists()
    assert "dry run" in capsys.readouterr().out


def test_asks_before_each_pack_and_skips_on_no(tmp_path, capsys):
    root = tmp_path / "skills"
    questions = []

    def ask(q):
        questions.append(q)
        return False

    assert inst.main([], root=root, ask=ask, opener=opener_for(GOOD)) == 0
    assert len(questions) == len(inst.PACKS)
    assert not root.exists()
    assert "skipped unslop" in capsys.readouterr().out


def test_pinned_commits_are_full_shas():
    for pack in inst.PACKS:
        assert len(pack["commit"]) == 40 and all(c in "0123456789abcdef" for c in pack["commit"])
