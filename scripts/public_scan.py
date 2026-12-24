"""Pattern scan for secrets and private data. Prints file, line and rule, never the matched text.

python scripts/public_scan.py [ROOT] [--history]      exit 0 clean, exit 1 blocked
"""
import re, subprocess, sys
from pathlib import Path

RULES = {
    "telegram token": r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b",
    "api key": r"\b(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xox[abprs]-[\w-]{10,}|AIza[\w-]{30,}|AKIA[A-Z0-9]{16}|ya29\.[\w-]{20,}|tskey-[\w-]{10,}|apify_api_\w{10,})",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "long hex near a secret word": r"(?i)(key|token|secret|password)\W{1,6}[0-9a-f]{32,64}\b",
    "secret with a value": r"(?m)^[ \t]*(export +)?[A-Z][A-Z0-9_]*(KEY|TOKEN|SECRET|PASSWORD)[ \t]*=[ \t]*[\"']?[A-Za-z0-9_\-]{12,}[\"']?[ \t]*$",
    "email address": r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}",
    "phone number": r"(?<![\w.+])\+\d{1,3}[ -]?\(?\d{2,5}\)?[ -]?\d{3,}(?:[ -]?\d{2,})*",
    "tailnet name": r"\b[a-z0-9-]+\.[a-z0-9-]+\.ts\.net\b",
    "user folder": r"(?i)([a-z]:\\{1,2}users\\{1,2}|/users/|/home/)(?!<|you\b|runner|example|\$|%)[a-z][\w.-]+",
}
OK_EMAIL = re.compile(
    r"(?i)@((.+\.)?example\.(com|org|net)|(.+\.)?[a-z0-9-]+\.example|(.+\.)?[a-z0-9-]+\.(test|invalid)|users\.noreply\.github\.com)$"
    r"|^(no-?reply|jobs-noreply|jobalerts-noreply|mailer-daemon|git)@"
)
OK_PHONE = re.compile(r"^\+(1[ -]?\(?555|0)")
OK_TAILNET = re.compile(r"(^|\.)(example|tailnet|your-tailnet)\.ts\.net$")
BAD_FILE = re.compile(
    r"(?i)(^|/)(\.env(\..+)?|assistant\.toml|himalaya\.toml|profile\.yml|cookies.*|client_secret.*\.json|token.*\.json"
    r"|.*\.(pdf|db|sqlite3?|pem|key|p12|log))$|(^|/)(data|\.browser)/|(^|/)cv/sources/|(^|/)cv/(master\.md|layout\.yml)$"
)
TEXT_META = (b"tEXt", b"iTXt", b"zTXt", b"eXIf")


def check_text(name, text):
    for rule, rx in RULES.items():
        for m in re.finditer(rx, text):
            hit = m.group(0)
            if rule == "email address" and OK_EMAIL.search(hit):
                continue
            if rule == "phone number" and OK_PHONE.search(hit):
                continue
            if rule == "tailnet name" and OK_TAILNET.search(hit):
                continue
            yield f"{name}:{text.count(chr(10), 0, m.start()) + 1}", rule


def check_binary(name, data):
    if data.startswith(b"\x89PNG") and any(c in data for c in TEXT_META):
        yield name, "image metadata"
    if data.startswith(b"\xff\xd8") and (b"Exif\x00" in data[:65536] or b"http://ns.adobe.com/xap" in data[:65536]):
        yield name, "image metadata"
    if not re.search(r"\.(png|jpe?g|webp|gif|ico|woff2?)$", name, re.I):
        yield name, "unexpected binary file"


def git(root, *args):
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def files(root):
    listed = git(root, "ls-files", "-co", "--exclude-standard", "-z")
    if listed is not None:
        return sorted({n for n in listed.decode("utf-8").split("\0") if n and (root / n).is_file()})
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and not {".git", "__pycache__", ".pytest_cache", ".venv"} & set(p.parts))


def scan(root, history=False):
    found = []
    for name in files(root):
        if BAD_FILE.search(name) and not re.search(r"\.example(\.|$)", name):
            found.append((name, "file must not be published"))
        data = (root / name).read_bytes()
        if b"\0" in data[:8192]:
            found += check_binary(name, data)
        else:
            found += check_text(name, data.decode("utf-8", "replace"))
    if history:
        log = git(root, "log", "--all", "--format=%an <%ae>%n%cn <%ce>%n%B", "-p", "--no-color") or b""
        # Drop the one-character diff marker (+, - or space) so "+@decorator" is not read as an address.
        text = "\n".join(re.sub(r"^[+\- ]", "", line) for line in log.decode("utf-8", "replace").split("\n"))
        found += {("git history", rule) for _, rule in check_text("log", text)}
        names = (git(root, "log", "--all", "--name-only", "--format=") or b"").decode("utf-8", "replace").split("\n")
        found += [("git history: " + n, "file must not be published") for n in sorted(set(names))
                  if n and BAD_FILE.search(n) and not re.search(r"\.example(\.|$)", n)]
    return found


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--history"]
    top = Path(args[0] if args else ".").resolve()
    hits = scan(top, "--history" in sys.argv)
    for where, rule in hits:
        print(f"BLOCK {where}  {rule}")
    print(f"{len(hits)} problem(s) in {len(files(top))} files")
    sys.exit(1 if hits else 0)
