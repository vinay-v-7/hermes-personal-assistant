"""The companion link script, with a fake GitHub. No network."""

import io
import json
import sys
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import link_companion as lc  # noqa: E402

START = "<!-- companion:start -->\n"
END = "<!-- companion:end -->"


def readme_with_block(tmp_path, body=""):
    path = tmp_path / "README.md"
    path.write_text(f"# Title\n\n{START}{body}{END}\n", encoding="utf-8")
    return path


def opener_for(status=200, private=False):
    def opener(req, timeout=None):
        if status == 404:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))
        return io.BytesIO(json.dumps({"private": private}).encode("utf-8"))
    return opener


def test_public_repo_gets_a_link(tmp_path):
    path = readme_with_block(tmp_path)
    code = lc.main(["--repo", "example-owner/companion-repo", "--text", "Finds jobs"], opener=opener_for(), readme=path)
    assert code == 0
    text = path.read_text(encoding="utf-8")
    assert "[companion-repo](https://github.com/example-owner/companion-repo). Finds jobs" in text


def test_private_or_missing_repo_changes_nothing(tmp_path, capsys):
    path = readme_with_block(tmp_path)
    before = path.read_text(encoding="utf-8")
    assert lc.main(["--repo", "a-b/c-d"], opener=opener_for(status=404), readme=path) == 1
    assert lc.main(["--repo", "a-b/c-d"], opener=opener_for(private=True), readme=path) == 1
    assert path.read_text(encoding="utf-8") == before
    assert "Nothing was changed" in capsys.readouterr().out


def test_no_network_changes_nothing(tmp_path, capsys):
    path = readme_with_block(tmp_path)
    def broken(req, timeout=None):
        raise OSError("offline")
    before = path.read_text(encoding="utf-8")
    assert lc.main(["--repo", "a-b/c-d"], opener=broken, readme=path) == 1
    assert path.read_text(encoding="utf-8") == before


def test_running_twice_replaces_the_line_instead_of_adding_one(tmp_path):
    path = readme_with_block(tmp_path)
    lc.main(["--repo", "a-b/first", "--text", "One"], opener=opener_for(), readme=path)
    lc.main(["--repo", "a-b/second", "--text", "Two"], opener=opener_for(), readme=path)
    text = path.read_text(encoding="utf-8")
    assert text.count("Companion project") == 1 and "second" in text and "first" not in text


def test_remove_empties_the_block(tmp_path):
    path = readme_with_block(tmp_path, body="Companion project: [x](https://github.com/a-b/x)\n")
    assert lc.main(["--remove"], readme=path) == 0
    text = path.read_text(encoding="utf-8")
    assert START + END in text


def test_dry_run_does_not_write(tmp_path, capsys):
    path = readme_with_block(tmp_path)
    before = path.read_text(encoding="utf-8")
    assert lc.main(["--repo", "a-b/c-d", "--dry-run"], opener=opener_for(), readme=path) == 0
    assert path.read_text(encoding="utf-8") == before
    assert "c-d" in capsys.readouterr().out


def test_bad_repo_name_is_refused(tmp_path):
    path = readme_with_block(tmp_path)
    try:
        lc.main(["--repo", "no slash here"], opener=opener_for(), readme=path)
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("expected a usage error")


def test_readme_without_the_markers_is_refused(tmp_path):
    path = tmp_path / "README.md"
    path.write_text("# no markers\n", encoding="utf-8")
    try:
        lc.main(["--repo", "a-b/c-d"], opener=opener_for(), readme=path)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
