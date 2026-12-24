"""The history check: clean history passes, and an address deleted from history is still caught.

Each test makes its own small git repository in a temp folder. Fake addresses are built at run time.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN = ROOT / "scripts" / "public_scan.py"


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=test", "-c", "user.email=test@example.com", *args],
                   check=True, capture_output=True)


def make_repo(folder: Path, files: dict[str, str]) -> None:
    folder.mkdir(parents=True)
    git(folder, "init", "-q")
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")


def scan_history(folder: Path):
    return subprocess.run([sys.executable, str(SCAN), str(folder), "--history"], capture_output=True, text=True, check=False)


def test_clean_history_passes_even_with_decorators_and_at_signs(tmp_path):
    repo = tmp_path / "clean"
    make_repo(repo, {"test_x.py": "@pytest.fixture\ndef f():\n    return 1\n", "NOTES.md": "Read @AGENTS.md first.\n"})
    result = scan_history(repo)
    assert result.returncode == 0, result.stdout


def test_address_only_in_history_is_still_caught(tmp_path):
    repo = tmp_path / "dirty"
    fake = "zed" + "@" + "outside" + ".org"
    make_repo(repo, {"notes.md": f"Contact {fake}\n"})
    git(repo, "rm", "-q", "notes.md")
    git(repo, "commit", "-q", "-m", "remove it")
    result = scan_history(repo)
    assert result.returncode == 1
    assert "git history" in result.stdout and "email address" in result.stdout
    assert fake not in result.stdout
