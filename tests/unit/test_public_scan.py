"""The public scan: planted fakes must be caught, a clean folder must pass, and matched text is never printed.

Every fake is built at run time from pieces, so this file itself does not trip the scan.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCAN = ROOT / "scripts" / "public_scan.py"


@pytest.fixture()
def repo(tmp_path):
    """A folder of its own. The shared test fixtures write settings into tmp_path itself, which the scan rightly blocks."""
    folder = tmp_path / "repo"
    folder.mkdir()
    return folder


def run_scan(folder: Path):
    return subprocess.run([sys.executable, str(SCAN), str(folder)], capture_output=True, text=True, check=False)


def test_clean_folder_passes(repo):
    (repo / "README.md").write_text("# Hello\n\nA plain file.\n", encoding="utf-8")
    result = run_scan(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_planted_telegram_token_is_blocked_and_not_printed(repo):
    fake = "1234567890" + ":" + "A" * 35  # built here, shape only
    (repo / "notes.py").write_text(f'TOKEN = "{fake}"\n', encoding="utf-8")
    result = run_scan(repo)
    assert result.returncode == 1
    assert "telegram token" in result.stdout
    assert fake not in result.stdout + result.stderr


def test_planted_private_email_is_blocked(repo):
    fake = "zed" + "@" + "outside" + ".org"
    (repo / "doc.md").write_text(f"Contact {fake}\n", encoding="utf-8")
    result = run_scan(repo)
    assert result.returncode == 1
    assert "email address" in result.stdout
    assert fake not in result.stdout


def test_example_email_is_allowed(repo):
    (repo / "doc.md").write_text("Use alex@example.com in tests.\n", encoding="utf-8")
    assert run_scan(repo).returncode == 0


def test_planted_user_folder_is_blocked(repo):
    fake = "C:" + "\\" + "Users" + "\\" + "someone" + "\\" + "Desktop"
    (repo / "setup.md").write_text(f"Path: {fake}\n", encoding="utf-8")
    result = run_scan(repo)
    assert result.returncode == 1
    assert "user folder" in result.stdout
