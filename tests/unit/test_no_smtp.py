import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (ROOT / "scripts", ROOT / "hermes")
PY_SMTP = re.compile(r"(import\s+smtplib|from\s+smtplib|smtp\.SMTP)", re.I)
TOML_SMTP = re.compile(r"(?m)^\s*\[?[^#\n]*smtp", re.I)


def test_no_smtp_code_in_scripts_or_hermes():
    hits: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix == ".py":
                text = path.read_text(encoding="utf-8")
                if PY_SMTP.search(text):
                    hits.append(str(path.relative_to(ROOT)))
            elif path.suffix == ".toml" or path.name.endswith(".toml.example"):
                text = path.read_text(encoding="utf-8")
                if TOML_SMTP.search(text):
                    hits.append(str(path.relative_to(ROOT)))
    assert hits == []


def test_mailtool_never_passes_send_flag():
    text = (ROOT / "scripts" / "runtime" / "mailtool.py").read_text(encoding="utf-8")
    assert '"--send"' not in text
    assert "'--send'" not in text
    assert "message send" not in text


def test_himalaya_examples_use_print_env_not_python_c():
    for name in ("himalaya.toml.example",):
        text = (ROOT / "hermes" / "himalaya" / name).read_text(encoding="utf-8")
        assert "python -c" not in text
        assert "scripts/print_env.py" in text
        assert "[accounts.personal]" in text
        assert "[accounts.professional]" in text
        assert "[accounts.person1]" not in text
        assert "[accounts.person2]" not in text
        assert not TOML_SMTP.search(text)
