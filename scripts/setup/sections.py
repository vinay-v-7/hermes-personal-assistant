"""The setup sections, in order: check, people, voice, brain, telegram, mail, calendar, overflow,
context, board, schedules, finish.

Each section returns True when it finished, False when it was skipped or stopped.
Nothing is written in a dry run. Secrets go straight to a profile's .env and are never printed.
"""

from __future__ import annotations

import os
import re
import secrets
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import common as C
import sync
import apply_config
import schedules
import board_service
import repair_himalaya
from . import hermes as H
from . import store
from .prompt import Prompter
from lib import note_writer
from lib import settings
from lib import soul
from lib.envfile import parse_env_text

REPO = C.REPO
SLUGS = ("person1", "person2")
DIGEST = ("articles", "news", "videos", "instagram", "jobs", "fellowships", "events")
WRITING = ("linkedin_post", "linkedin_article", "medium")
TONES = [("formal", "Formal"), ("warm", "Warm"), ("brisk", "Brisk"), ("playful", "Playful"), ("plain", "Plain")]
HUMOUR = [("none", "None"), ("light", "Light"), ("dry", "Dry")]
LENGTH = [("very short", "Very short"), ("short", "Short"), ("medium", "Medium")]
SPELLING = [("British", "British"), ("American", "American"), ("other", "Other")]
EMOJI = [("never", "Never"), ("rarely", "Rarely")]
VOICE_DEFAULTS = {"tone": "warm", "humour": "none", "length": "short", "spelling": "British", "emoji": "never", "avoid": "", "extra": ""}
MODEL_RE = settings.MODEL_RE
TWO_PEOPLE_NOTE = (
    "Both assistants run under one account on this computer. Each keeps separate files, "
    "but this is not a security wall. Anyone who can sign in to this computer can read both."
)
PAID_PHRASE = "I accept paid usage"
BRAIN_WORDS = ("ember", "harbor", "lantern", "meadow", "copper", "velvet")
TELEGRAM_TOKEN = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{20,}$")
OPTIONAL_ANSWER = ""


@dataclass
class Ctx:
    prompter: Prompter
    runner: Callable[..., Any] = subprocess.run
    dry_run: bool = False
    imap_check: Callable[[str, str], bool] | None = None
    state: dict = field(default_factory=dict)
    settings: dict = field(default_factory=dict)

    # helpers ----------------------------------------------------------
    def say(self, text: str = "") -> None:
        self.prompter.say(text)

    def ask(self, *args, **kwargs) -> str:
        return self.prompter.ask(*args, **kwargs)

    def choose(self, question: str, options, default: str) -> str:
        return self.prompter.choose(question, options, default)

    def confirm(self, question: str, default: bool = False) -> bool:
        return self.prompter.confirm(question, default)

    def secret(self, question: str) -> str:
        return self.prompter.secret(question)

    def run(self, argv: list[str], may_fail: bool = False) -> int:
        return C.run(argv, dry_run=self.dry_run, runner=self.runner, may_fail=may_fail)

    def capture(self, argv: list[str], timeout: float | None = None) -> tuple[int, str]:
        if self.dry_run:
            self.say(f"would run: {C.display(argv)}")
            return 0, ""
        result = self.runner(argv, capture_output=True, text=True, check=False, timeout=timeout)
        return int(result.returncode), str(result.stdout or "")

    def write(self, path: Path, text: str, mode: int | None = None, what: str = "") -> None:
        if self.dry_run:
            self.say(f"would write {what or path}")
            return
        store.atomic_write(path, text, mode)

    def people(self) -> list[dict[str, Any]]:
        return list(self.settings.get("people") or [])

    def person(self, slug: str) -> dict[str, Any]:
        return next(p for p in self.people() if p["slug"] == slug)

    def save_settings(self) -> None:
        if self.dry_run:
            self.say(f"would write {settings.settings_path()}")
            return
        store.save_settings(self.settings)


def _nonempty(limit: int, label: str):
    def check(value: str) -> str | None:
        if not value.strip():
            return f"{label} is needed."
        if len(value) > limit:
            return f"{label} must be {limit} characters or fewer."
        if "\n" in value or "\r" in value:
            return f"{label} must be one line."
        return None
    return check


def _zone_check(value: str) -> str | None:
    from zoneinfo import ZoneInfo
    try:
        ZoneInfo(value)
        return None
    except Exception:
        return "That is not a known time zone name. Example: Europe/London or America/New_York."


def guess_zone() -> str:
    """The computer's zone name when the system gives one, else UTC. The person can change it."""
    tz = os.environ.get("TZ", "").strip()
    if tz and _zone_check(tz) is None:
        return tz
    try:
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            name = target.split("zoneinfo/", 1)[1]
            if _zone_check(name) is None:
                return name
    except OSError:
        pass
    return "UTC"


def _list_check(allowed: tuple[str, ...], low: int, high: int):
    def check(value: str) -> str | None:
        items = [v.strip() for v in value.split(",") if v.strip()]
        if not low <= len(items) <= high:
            return f"Give {low} to {high} items, separated by commas."
        bad = [v for v in items if v not in allowed]
        if bad:
            return f"Not in the list: {', '.join(bad)}. Choose from: {', '.join(allowed)}."
        return None
    return check


def _split(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def require_people(ctx: Ctx) -> bool:
    if ctx.people():
        return True
    ctx.say("No people are set up yet. Run the people section first: python setup_assistant.py --section people")
    return False


# ---------- 1. check ----------

def sec_check(ctx: Ctx) -> bool:
    ctx.say(f"Python: {sys.version.split()[0]}")
    if not H.python_ok():
        ctx.say("Python 3.11 or later is needed. Install it from python.org, then run this again.")
        return False
    if not H.which("git"):
        ctx.say("Git is needed. Install it from git-scm.com, then run this again.")
        return False
    hermes = H.find_hermes()
    if hermes is None:
        ctx.say("Hermes Agent is not installed. Install it with this command, then come back:")
        ctx.say("  " + H.install_command())
        if not ctx.confirm("Have you installed Hermes Agent?"):
            return False
        hermes = H.find_hermes()
        if hermes is None:
            ctx.say("Hermes Agent still cannot be found. Open a new terminal and run this again.")
            return False
    missing = H.missing_cron_flags(hermes, ctx.runner)
    if missing:
        ctx.say("This Hermes version does not show the options the scheduled jobs need: " + ", ".join(missing))
        ctx.say("The jobs may not be created. Check the Hermes version before going on.")
        if not ctx.confirm("Continue anyway?"):
            return False
    if not C.venv_python().exists():
        if not ctx.confirm("Create the private Python environment and install requirements.txt?", default=True):
            return False
    ok = H.ensure_venv(dry_run=ctx.dry_run, runner=ctx.runner, say=ctx.say)
    if not ok:
        ctx.say("The Python environment could not be made. Run the command again after fixing the error above.")
    return ok


# ---------- 2. people ----------

def sec_people(ctx: Ctx) -> bool:
    ctx.say("I will ask about each person, then the general settings. Defaults are in brackets.")
    count = int(ctx.choose("How many people will use the assistant?", [("1", "One person"), ("2", "Two people")], "1"))
    if count == 2:
        ctx.say(TWO_PEOPLE_NOTE)
        if not ctx.confirm("Continue with two people?", default=True):
            return False
    old_general = dict(ctx.settings.get("general") or {})
    general = {
        "language": ctx.ask("Language code", default=old_general.get("language", "en")),
        "country": ctx.ask("Country code", default=old_general.get("country", "US")),
        "currency": ctx.ask("Currency code", default=old_general.get("currency", "USD")),
        "city": ctx.ask("City (optional)", default=old_general.get("city", ""), optional=True),
    }
    old_people = {p["slug"]: p for p in ctx.people()}
    people = []
    for index in range(count):
        slug = SLUGS[index]
        old = old_people.get(slug, {})
        ctx.say(f"\nPerson {index + 1}")
        name = ctx.ask("Name", default=old.get("name"), check=_nonempty(60, "Name"))
        row = {
            **old,
            "slug": slug,
            "name": name,
            "address": ctx.ask("What should the bot call you?", default=old.get("address", name), check=_nonempty(60, "Address")),
            "pronouns": ctx.ask("Pronouns", default=old.get("pronouns", "they/them"), check=_nonempty(40, "Pronouns")),
            "timezone": ctx.ask("Time zone (IANA name)", default=old.get("timezone", guess_zone()), check=_zone_check),
            "interests": _split(ctx.ask("Main interests, 3 to 8, separated by commas", default=", ".join(old.get("interests", [])) or None,
                                        check=lambda v: None if 3 <= len(_split(v)) <= 8 else "Give 3 to 8 interests.")),
            "digest_sections": _split(ctx.ask(
                f"Digest sections, separated by commas ({', '.join(DIGEST)})",
                default=",".join(old.get("digest_sections", ["articles", "news", "videos"])),
                check=_list_check(DIGEST, 1, len(DIGEST)))),
            "writing": _split(ctx.ask(
                f"Writing kinds ({', '.join(WRITING)})",
                default=",".join(old.get("writing", ["linkedin_post", "linkedin_article"])),
                check=_list_check(WRITING, 1, len(WRITING)))),
            "bot_name": old.get("bot_name", name),
            "board_port": 8781 + index,
            "board_https_port": 8443 + index,
        }
        people.append(row)
    data = {
        **ctx.settings,
        "general": general,
        "people": people,
        "overflow": {"helper": "none", "polish": "none", **(ctx.settings.get("overflow") or {})},
        "brain": {"policy": "free_only", "providers": ["openrouter"], **(ctx.settings.get("brain") or {})},
    }
    ctx.say("\nSummary")
    for row in people:
        ctx.say(f"  {row['name']} ({row['slug']}): {row['timezone']}; digest: {', '.join(row['digest_sections'])}")
    if not ctx.confirm("Save these answers?", default=True):
        return False
    ctx.settings = data
    ctx.save_settings()
    if ctx.dry_run:
        ctx.say("Dry run: the Hermes profiles are not created.")
        return True
    hermes = H.find_hermes()
    if hermes is None:
        ctx.say("Hermes Agent cannot be found, so the profiles were not created. Run the check section first.")
        return False
    isolated = H.supports_isolated_auth(hermes, ctx.runner)
    if count == 2 and not isolated:
        ctx.say("This Hermes version does not offer --isolated-auth. The two profiles will share sign-ins.")
    for row in people:
        if not H.ensure_profile(row["slug"], hermes=hermes, runner=ctx.runner, dry_run=False,
                                created=ctx.state["profiles_created"], isolated=isolated and count == 2,
                                confirm=ctx.confirm, say=ctx.say):
            ctx.say(f"The profile for {row['slug']} could not be made. Fix the error above and run this section again.")
            return False
    return True


# ---------- 3. voice ----------

VOICE_ORDER = ["bot_name", "tone", "humour", "length", "spelling", "emoji", "avoid", "extra"]


def _ask_voice_item(ctx: Ctx, key: str, a: dict[str, str]) -> None:
    if key == "bot_name":
        a[key] = ctx.ask("Bot name (up to 30 characters)", default=a.get(key), check=_nonempty(30, "Bot name"))
    elif key == "tone":
        a[key] = ctx.choose("Tone", TONES, a[key])
    elif key == "humour":
        a[key] = ctx.choose("Humour", HUMOUR, a[key])
    elif key == "length":
        a[key] = ctx.choose("Reply length", LENGTH, a[key])
    elif key == "spelling":
        a[key] = ctx.choose("Spelling", SPELLING, a[key])
    elif key == "emoji":
        a[key] = ctx.choose("Emoji", EMOJI, a[key])
    elif key == "avoid":
        a[key] = ctx.ask("Words or phrases to avoid (optional)", default=a[key] or None, optional=True, check=lambda v: None if len(v) <= 200 else "Keep it under 200 characters.")
    elif key == "extra":
        a[key] = ctx.ask("Anything else (optional, up to 600 characters)", default=a[key] or None, optional=True, check=lambda v: None if len(v) <= 600 else "Keep it under 600 characters.")


def _first_sentence(text: str) -> str:
    return text.split(". ", 1)[0].rstrip(".") + "."


def samples(a: dict[str, str]) -> list[str]:
    """Three sample replies. Humour appears only in the first one."""
    openers = {
        "formal": ("Certainly.", "I am sorry."), "warm": ("Of course.", "I am sorry about that."),
        "brisk": ("Done.", "Bad news."), "playful": ("On it!", "Oops."), "plain": ("OK.", "Sorry."),
    }
    ok, sorry = openers[a["tone"]]
    reminder = f"{ok} I set a reminder for 9:00 on Friday."
    if a["humour"] == "light":
        reminder += " Coffee first, then the rest."
    elif a["humour"] == "dry":
        reminder += " I will try not to nag."
    if a["emoji"] == "rarely":
        reminder += " 🙂"
    if a["length"] == "very short":
        reminder = _first_sentence(reminder)
    elif a["length"] == "medium":
        reminder += " Tell me if you want it changed."
    bad = f"{sorry} The mailbox did not answer, so I will try again in ten minutes."
    serious = "I am here if you want to talk. Take the time you need."
    if a["length"] == "very short":
        bad, serious = _first_sentence(bad), _first_sentence(serious)
    return [reminder, bad, serious]


def soul_text(template: str, row: dict[str, Any], a: dict[str, str]) -> str:
    lines = [f"Tone: {a['tone']}.", f"Humour: {a['humour']}.", f"Reply length: {a['length']}.",
             f"Spelling: {a['spelling']}.", f"Emoji: {a['emoji']}."]
    if a["avoid"]:
        lines.append(f"Avoid these words or phrases: {a['avoid']}.")
    if a["extra"]:
        lines.append(a["extra"])
    values = {"bot_name": a["bot_name"], "name": row["name"], "address": row["address"], "pronouns": row["pronouns"]}
    return soul.render(template, values, "\n".join(lines))


def sec_voice(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    template = (REPO / "hermes" / "SOUL.template.md").read_text(encoding="utf-8")
    for row in ctx.people():
        ctx.say(f"\nVoice for {row['name']}'s bot")
        a = {**VOICE_DEFAULTS, "bot_name": row.get("bot_name", row["name"]), **(row.get("voice") or {})}
        for key in VOICE_ORDER:
            _ask_voice_item(ctx, key, a)
        while True:
            ctx.say("Sample replies:")
            for number, text in enumerate(samples(a), 1):
                ctx.say(f"  {number}. {text}")
            choice = ctx.choose("Keep this voice?", [("keep", "Keep it"), ("change", "Change one answer"), ("restart", "Start again")], "keep")
            if choice == "keep":
                break
            if choice == "restart":
                a = {**VOICE_DEFAULTS, "bot_name": a["bot_name"]}
                for key in VOICE_ORDER:
                    _ask_voice_item(ctx, key, a)
            else:
                which = ctx.ask(f"Which answer? ({', '.join(VOICE_ORDER)})", check=lambda v: None if v in VOICE_ORDER else "Type one of the names listed.")
                _ask_voice_item(ctx, which, a)
        try:
            text = soul_text(template, row, a)
        except soul.SoulError as exc:
            ctx.say(f"The voice could not be used: {exc}. Start this section again.")
            return False
        ctx.write(C.assistant_dir() / "profiles" / row["slug"] / "SOUL.md", text, what=f"SOUL.md for {row['slug']}")
        row["bot_name"] = a["bot_name"]
        row["voice"] = {k: a[k] for k in VOICE_ORDER}
    ctx.save_settings()
    return True


# ---------- 4. brain ----------

def plain_error(output: str) -> str:
    text = output.lower()
    if "invalid api key" in text or "401" in text or "unauthorized" in text:
        return "The key was rejected. Check that you copied the whole key."
    if "402" in text or "credit" in text or "payment" in text:
        return "The account has no credit left."
    if "429" in text or "rate limit" in text:
        return "The provider is rate limiting. Wait a minute and try again."
    if "404" in text or "not found" in text:
        return "The model name was not found."
    if "tool" in text and ("support" in text or "not allowed" in text):
        return "This model cannot use tools, which the assistant needs."
    if "context" in text and ("length" in text or "too small" in text or "window" in text):
        return "The model's context is too small."
    return "The model did not answer. Check your connection and try again."


def brain_check(ctx: Ctx, row: dict[str, Any], hermes: str) -> bool:
    word = secrets.choice(BRAIN_WORDS)
    folder = C.profile_dir(row["slug"]) / "workspace"
    target = folder / "brain-check.txt"
    if ctx.dry_run:
        ctx.say(f"would ask the model for {row['slug']} to read a test file and answer")
        return True
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text(word + "\n", encoding="utf-8")
    try:
        question = "Read the file workspace/brain-check.txt and reply with only the word written in it."
        try:
            code, out = ctx.capture([hermes, "-p", row["slug"], "chat", "-q", question, "-Q"], timeout=180)
        except subprocess.TimeoutExpired:
            ctx.say("The model took too long to answer. Try again later.")
            return False
        if code == 0 and word in out.lower():
            ctx.say(f"The model answered correctly for {row['name']}.")
            return True
        ctx.say(plain_error(out))
        return False
    finally:
        if target.exists():
            target.unlink()


BRAIN_CHOICES = [
    ("free", "Free models on OpenRouter (recommended)"),
    ("openrouter", "OpenRouter, paid models"),
    ("anthropic", "Anthropic (paid)"),
    ("gemini", "Google Gemini (paid)"),
    ("deepseek", "DeepSeek (paid)"),
    ("xai", "xAI (paid)"),
    ("custom", "Another OpenAI-compatible service"),
    ("local", "A model on this computer (LM Studio or Ollama)"),
]
PAID_KINDS = ("openrouter", "anthropic", "gemini", "deepseek", "xai")
KEY_ENV = {"free": "OPENROUTER_API_KEY", "openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
           "gemini": "GEMINI_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "xai": "XAI_API_KEY"}
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,19}$")
CONTEXT_FLOOR = 65536
LOCAL_HOSTS = ("localhost", "127.0.0.1")
OLLAMA_BASE = "http://127.0.0.1:11434/v1"


def endpoint_problem(url: str) -> str | None:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return None
    if parts.scheme == "http" and parts.hostname in LOCAL_HOSTS:
        return None
    return "The address must start with https://, or be localhost on this computer."


def urlsplit_host(url: str) -> str | None:
    from urllib.parse import urlsplit
    return urlsplit(url).hostname


def _context_check(value: str) -> str | None:
    if not value.isdigit() or int(value) < CONTEXT_FLOOR:
        return f"The context must be at least {CONTEXT_FLOOR} tokens."
    return None


def _model_check(free_only: bool):
    def check(value: str) -> str | None:
        if not MODEL_RE.match(value):
            return "Use letters, digits, dots, dashes, colons or slashes."
        if free_only and not value.endswith(":free"):
            return "Free models end with :free. Pick a paid option for other models."
        return None
    return check


def _keys_for_people(ctx: Ctx, key_env: str) -> bool:
    people = ctx.people()
    shared = len(people) == 2 and ctx.confirm(f"Use one {key_env} for both people? Separate keys let you revoke one alone.", default=True)
    targets_by_key: list[tuple[list[dict[str, Any]], str]] = []
    if shared:
        ctx.say("Key: paste it at the hidden prompt. It goes only to each person's .env.")
        key = ctx.secret(f"{key_env} (used for both people)")
        if not key:
            ctx.say("No key entered. Nothing was saved.")
            return False
        targets_by_key.append((people, key))
        key = ""
    else:
        for row in people:
            ctx.say("Key: paste it at the hidden prompt. It goes only to this person's .env.")
            key = ctx.secret(f"{key_env} for {row['name']}")
            if not key:
                ctx.say("No key entered. Nothing was saved.")
                return False
            targets_by_key.append(([row], key))
            key = ""
    for targets, key in targets_by_key:
        for target in targets:
            if ctx.dry_run:
                ctx.say(f"would save {key_env} for {target['name']}")
            else:
                store.set_env_values(store.env_path(target["slug"]), {key_env: key})
                ctx.say(f"Key saved for {target['name']}.")
    return True


def sec_brain(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    ctx.say("The brain is the model that answers in Telegram.")
    ctx.say("Everything you send the bot goes to this provider, including mail text it reads for you.")
    ctx.say("Free services may keep or train on it. Read their terms first.")
    kind = ctx.choose("Which kind of model?", BRAIN_CHOICES, "free")
    base = None
    name = ""
    context = ""
    key_env = KEY_ENV.get(kind)
    if kind == "local":
        local = ctx.choose("Which local service?", [("lmstudio", "LM Studio"), ("ollama", "Ollama")], "lmstudio")
        ctx.say("A 64K context needs a lot of memory. Check that this computer can run the model.")
        model = ctx.ask("Model ID as the local service names it", check=_model_check(False))
        context = ctx.ask("Context size in tokens", default="65536", check=_context_check)
        provider = "lmstudio" if local == "lmstudio" else "custom:ollama"
        if local == "ollama":
            base, name = OLLAMA_BASE, "ollama"
        key_env = None
    elif kind == "custom":
        name = ctx.ask("Short name for this service (lowercase letters, digits, dashes)",
                       check=lambda v: None if NAME_RE.match(v) else "Use 1 to 20 lowercase letters, digits, dashes or underscores, starting with a letter.")
        base = ctx.ask("Address of the service", default="https://", check=endpoint_problem)
        model = ctx.ask("Model ID", check=_model_check(False))
        context = ctx.ask("Context size in tokens", default="65536", check=_context_check)
        provider = f"custom:{name}"
        key_env = None if urlsplit_host(base) in LOCAL_HOSTS else f"{name.upper().replace('-', '_')}_API_KEY"
    else:
        provider = "openrouter" if kind == "free" else kind
        model = ctx.ask("Model ID (for example vendor/model:free)", check=_model_check(kind == "free"))
    is_local = bool(base) and urlsplit_host(base) in LOCAL_HOSTS
    policy = "free_only"
    if kind in PAID_KINDS or (kind == "custom" and not is_local):
        ctx.say("Paid use is charged by the provider for every request.")
        if ctx.ask(f"Type exactly '{PAID_PHRASE}' to continue") != PAID_PHRASE:
            ctx.say("Not confirmed. Nothing was changed. Run this section again to pick a free option.")
            return False
        policy = "allow_paid"
    if key_env and not _keys_for_people(ctx, key_env):
        return False
    pairs: list[tuple[str, str]] = []
    if provider.startswith("custom:"):
        pairs.append((f"providers.{name}.api", base or ""))
        if key_env:
            pairs.append((f"providers.{name}.key_env", key_env))
        pairs += [(f"providers.{name}.default_model", model),
                  (f"providers.{name}.models.{model}.context_length", context or str(CONTEXT_FLOOR))]
    pairs += [("model.default", model), ("model.provider", provider)]
    hermes = H.find_hermes()
    if hermes is None:
        ctx.say("Hermes Agent cannot be found. Run the check section first.")
        return False
    for row in ctx.people():
        for key_name, value in pairs:
            if ctx.run([hermes, "-p", row["slug"], "config", "set", key_name, value]) != 0:
                ctx.say(f"Could not set {key_name} for {row['slug']}.")
                return False
    ctx.settings["brain"] = {"policy": policy, "providers": [provider], "context": context or "not verified"}
    ctx.save_settings()
    guard = [C.venv_python(), REPO / "scripts" / "ops" / "check_free_models.py"]
    if ctx.run([str(a) for a in guard]) != 0:
        ctx.say("The model did not pass the model check, so this section is not finished. Pick another model.")
        return False
    for row in ctx.people():
        if not brain_check(ctx, row, hermes):
            ctx.say("The test failed. Pick another model or key, then run this section again.")
            return False
    return True


# ---------- 5. telegram ----------

def sec_telegram(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    ctx.say("Create a bot with @BotFather in Telegram, one per person. Paste each token at the hidden prompt.")
    ctx.say("Then give the numeric Telegram user ID of that person, so only they can use the bot.")
    if not ctx.confirm("Set up Telegram now? Skip it to add it later", default=True):
        return False
    for row in ctx.people():
        token = ctx.secret(f"Bot token for {row['name']}")
        if not TELEGRAM_TOKEN.match(token):
            ctx.say("That does not look like a BotFather token. Nothing was saved for this person.")
            return False
        user_id = ctx.ask(f"Numeric Telegram user ID of {row['name']}", check=lambda v: None if v.isdigit() else "Use digits only.")
        if not ctx.dry_run:
            store.set_env_values(store.env_path(row["slug"]), {"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_ALLOWED_USERS": user_id})
            ctx.say(f"Saved for {row['slug']}.")
        else:
            ctx.say(f"would save the bot token and user ID for {row['slug']}")
    ctx.say("Verified on deployment: a test message to each bot is not sent by this flow. Send /start to each bot yourself.")
    return True


# ---------- 6. mail ----------

def gmail_login_ok(address: str, password: str) -> bool:
    """Read-only check: sign in, then sign out. Nothing is read or changed."""
    import imaplib
    try:
        conn = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30)
    except OSError:
        return False
    try:
        conn.login(address, password)
        return True
    except (imaplib.IMAP4.error, OSError):
        return False
    finally:
        try:
            conn.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def sec_mail(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    check = ctx.imap_check or gmail_login_ok
    ctx.say("Mail is optional. Each Gmail account needs an app password (2-Step Verification must be on).")
    for row in ctx.people():
        count = ctx.choose(f"How many Gmail accounts for {row['name']}?", [("0", "None"), ("1", "One"), ("2", "Two (personal and professional)")], "0")
        names = [("personal", "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"), ("professional", "GMAIL_PROFESSIONAL_ADDRESS", "GMAIL_PROFESSIONAL_APP_PASSWORD")]
        for label, addr_key, pw_key in names[: int(count)]:
            address = ctx.ask(f"{label.title()} Gmail address", check=lambda v: None if "@" in v and " " not in v else "Enter a full address with @.")
            password = ctx.secret(f"App password for {address}").replace(" ", "")
            if not password:
                ctx.say("No password entered. This account was not saved.")
                continue
            if ctx.dry_run:
                ctx.say(f"would check the {label} account and save it")
                continue
            if not check(address, password):
                ctx.say("Could not sign in with that address and password. This account was not saved.")
                continue
            store.set_env_values(store.env_path(row["slug"]), {addr_key: address, pw_key: password})
            ctx.say(f"{label.title()} account saved.")
    if not ctx.dry_run:
        repair_himalaya.main([])
    return True


# ---------- 6b. calendar ----------

def _client_file_ok(path: Path) -> bool:
    import json
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and ("installed" in data or "web" in data)


def sec_calendar(ctx: Ctx) -> bool:
    from lib import gcal
    if not require_people(ctx):
        return False
    secret = gcal.client_secret_path()
    ctx.say("Calendar needs a Google Cloud OAuth client that you make yourself:")
    ctx.say("1. In Google Cloud Console, create a project and enable the Google Calendar API.")
    ctx.say("2. Create an OAuth client of type 'Desktop app' and download its JSON file.")
    ctx.say(f"3. Save that file as {secret}")
    ctx.say("The only permission asked for is calendar events. Each account gets one consent screen.")
    if not ctx.confirm("Set up the calendar now? Skip it to add it later", default=True):
        return False
    if not ctx.dry_run and not secret.is_file():
        ctx.say(f"The file is not at {secret} yet. Save it there, then run this section again.")
        return False
    if not ctx.dry_run and not _client_file_ok(secret):
        ctx.say("That file does not look like a Google OAuth client file. Download it again from Google Cloud.")
        return False
    import repair_himalaya
    from lib.envfile import load_dotenv
    for row in ctx.people():
        boxes = repair_himalaya.mailboxes(load_dotenv(store.env_path(row["slug"])))
        if not boxes:
            ctx.say(f"{row['name']} has no mail accounts, so the calendar cannot be connected yet. Set up mail first.")
            continue
        for label, _address, _pw in boxes:
            if not ctx.confirm(f"Connect the calendar for {row['name']}'s {label} account? A browser window will open.", default=True):
                continue
            argv = [C.venv_python(), REPO / "scripts" / "ops" / "calendar_auth.py", row["slug"], label]
            ctx.run([str(a) for a in argv], may_fail=True)
    return True


# ---------- 7. overflow ----------

def pick_model(ctx: Ctx, label: str, recommended: str, tool_default: str) -> str:
    choice = ctx.choose(f"Model for {label}", [
        ("recommended", f"Recommended: {recommended or 'tool default'}"),
        ("default", "The tool's own default"),
        ("typed", "Type a model name"),
    ], "recommended")
    if choice == "recommended":
        return recommended
    if choice == "default":
        return ""
    return ctx.ask(f"Model name for {label}", check=lambda v: None if MODEL_RE.match(v) else "Use letters, digits, dots, dashes, colons or slashes.")


def sec_overflow(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    ctx.say("Overflow hands long research and writing to a second AI tool. It uses your own account with that tool.")
    helper = ctx.choose("Research and writing helper", [("claude", "Claude Code"), ("none", "None for now")], "claude")
    polish = ctx.choose("Editing pass (polish)", [("claude", "Claude Code with the unslop skill"), ("cursor", "Cursor agent"), ("none", "None (drafts marked not polished)")], "claude" if helper == "claude" else "none")
    models = {"collect_model": "", "write_model": "", "polish_model": ""}
    if helper == "claude" or polish == "claude":
        claude = H.which("claude")
        if not claude:
            ctx.say("Claude Code was not found. Install it from Anthropic's official site, then run this section again.")
            helper, polish = "none", "none"
        else:
            if not _claude_signed_in(ctx, claude):
                ctx.say("Claude Code is not signed in.")
                if ctx.confirm("Sign in now? Your browser will open.", default=True):
                    ctx.run([claude, "auth", "login"], may_fail=True)
                if not _claude_signed_in(ctx, claude):
                    ctx.say("Still not signed in. Overflow is turned off for now.")
                    helper, polish = "none", "none"
    if helper == "claude":
        models["collect_model"] = pick_model(ctx, "collecting news", "claude-haiku-5-5", "")
        models["write_model"] = pick_model(ctx, "writing", "", "")
    if polish == "claude":
        models["polish_model"] = pick_model(ctx, "polishing", "", "")
    if helper == "claude" and not _model_tests(ctx, models):
        return False
    if polish == "claude" and not _unslop_present():
        if ctx.confirm("The polish pass needs the unslop skill. Install it now?", default=True):
            ctx.run([sys.executable, str(REPO / "scripts" / "install_skills.py"), "--only", "unslop"], may_fail=True)
    if polish == "cursor" and not H.which("agent"):
        ctx.say("The Cursor agent command was not found. Overflow polish is set to none for now.")
        polish = "none"
    ctx.settings["overflow"] = {"helper": helper, "polish": polish, **models}
    ctx.save_settings()
    return True


def _claude_signed_in(ctx: Ctx, claude: str) -> bool:
    if ctx.dry_run:
        return True  # a dry run does not call the tool
    code, out = ctx.capture([claude, "auth", "status", "--json"], timeout=60)
    if code != 0:
        return False
    try:
        import json
        return bool(json.loads(out).get("loggedIn"))
    except ValueError:
        return False


def _unslop_present() -> bool:
    return (Path.home() / ".claude" / "skills" / "unslop" / "SKILL.md").exists()


def _model_tests(ctx: Ctx, models: dict[str, str]) -> bool:
    if ctx.dry_run:
        ctx.say("would test each chosen model with a short question")
        return True
    claude = H.which("claude")
    for name in sorted({m for m in models.values() if m}):
        argv = [claude, "-p", "Reply with the word ready.", "--model", name, "--tools", "", "--max-turns", "1", "--output-format", "text"]
        try:
            code, out = ctx.capture(argv, timeout=60)
        except subprocess.TimeoutExpired:
            code, out = 1, "timeout"
        if code == 0 and "ready" in out.lower():
            ctx.say(f"Model {name} answered.")
            continue
        ctx.say(f"Model {name} did not answer ({plain_error(out)})")
        choice = ctx.choose("What now?", [("default", "Use the tool's default"), ("unverified", "Keep it as not verified")], "default")
        for key, value in models.items():
            if value == name:
                models[key] = "" if choice == "default" else value
    return True


# ---------- 8. context keeper ----------

WRITER_CHOICES = [
    ("none", "No tool: keep a plain extract of the last messages. Nothing leaves this computer"),
    ("claude", "Claude Code"),
    ("cursor", "Cursor agent"),
    ("antigravity", "Google Antigravity (agy)"),
    ("command", "Another AI tool with a command line"),
    ("model", "An AI model through Hermes"),
]
WRITER_LABEL = {"claude": "Claude Code", "cursor": "Cursor", "antigravity": "Antigravity",
                "command": "that tool", "model": "that model's provider"}
NOTE_TEST_CHAT = [
    {"role": "user", "content": "Help me plan a small garden shed. The budget is 400."},
    {"role": "assistant", "content": "A 2 by 3 metre shed fits. Pine is the cheapest wood."},
    {"role": "user", "content": "Pine is fine. Next I need a list of parts."},
]


def _needs_free(ctx: Ctx) -> bool:
    """True when a typed model ID must end with :free. A model on this computer need not."""
    brain = ctx.settings.get("brain") or {}
    return brain.get("policy", "free_only") == "free_only" and "openrouter" in brain.get("providers", ["openrouter"])


def _side_models_check(value: str) -> str | None:
    bad = [v for v in _split(value) if _model_check(True)(v)]
    return f"Each model ID must end with :free. Check: {', '.join(bad)}" if bad else None


def _split_args(text: str) -> list[str]:
    """Split typed arguments. Quotes group words. On Windows a backslash is part of a path."""
    return shlex.split(text.replace("\\", "\\\\") if os.name == "nt" else text)


def _args_check(value: str) -> str | None:
    try:
        args = _split_args(value)
    except ValueError:
        return "A quote is not closed."
    if any(arg.split("=", 1)[0] in settings.UNSAFE_FLAGS for arg in args):
        return "Flags that skip permission checks are not allowed."
    return None


def _writer_found(name: str, command: list[str]) -> bool:
    program = {"claude": "claude", "cursor": "agent", "antigravity": "agy"}.get(name)
    if name == "model":
        return True
    return bool(H.which(program or command[0]))


def _ask_writer(ctx: Ctx, question: str, skip: str, command: list[str]) -> tuple[str, str, list[str]]:
    """One writer slot: (writer, model, command). Answers "none" when anything is refused."""
    options = [(value, label) for value, label in WRITER_CHOICES if value == "none" or value != skip]
    name = ctx.choose(question, options, "none")
    if name == "none":
        return "none", "", command
    ctx.say(f"Each time a chat is saved or compressed, its text goes to {WRITER_LABEL[name]} without asking you.")
    ctx.say("That text can include mail the bot read for you. It also counts against your plan or limits there.")
    if not ctx.confirm("Allow this?", default=False):
        return "none", "", command
    if name in ("antigravity", "command"):
        ctx.say("This setup cannot switch off that tool's own abilities, so text in a mail could try to steer it.")
        ctx.say("It runs in an empty temporary folder. Pick another writer if you are not sure.")
        if not ctx.confirm("Use it anyway?", default=False):
            return "none", "", command
    if name == "command":
        program = ctx.ask("Program name (for example gemini)")
        ctx.say("Type its arguments for one question without a window. {input_file} becomes the file to read,")
        ctx.say("and {model} the model name. Without {input_file} the text is sent on standard input.")
        args = ctx.ask("Arguments (optional)", optional=True, check=_args_check)
        command = [program, *_split_args(args)]
    if not _writer_found(name, command):
        ctx.say("That program was not found on this computer, so it is not used. Install it, then run this section again.")
        return "none", "", command
    model = ""
    if name == "model":
        if ctx.choose("Which model writes the notes?", [("same", "The model the bot already uses"),
                                                        ("typed", "Type a model ID from the same provider")], "same") == "typed":
            model = ctx.ask("Model ID for notes", check=_model_check(_needs_free(ctx)))
        ctx.say("Checked on first use: Hermes makes this call, so setup cannot test it.")
    elif name != "command" or any("{model}" in arg for arg in command):
        model = pick_model(ctx, "saved notes", "claude-haiku-5-5" if name == "claude" else "", "")
        if not model and name == "command":
            model = ctx.ask("Model name for saved notes", check=lambda v: None if MODEL_RE.match(v) else "That is not a valid model name.")
    return name, model, command


def _note_test(ctx: Ctx, name: str, model: str, command: list[str]) -> bool:
    """Ask a command writer for a note on a made-up chat. True when it is kept."""
    if name not in note_writer.COMMAND_WRITERS:
        return True
    if ctx.dry_run:
        ctx.say(f"would test {WRITER_LABEL[name]} with a made-up chat")
        return True
    ctx.say(f"Testing {WRITER_LABEL[name]} with a made-up chat. This can take two minutes.")
    from lib.context_keeper import build_compact_input
    body = note_writer.write(name, model, build_compact_input(NOTE_TEST_CHAT), command, runner=ctx.runner)
    if body and "shed" in body.lower():
        ctx.say("It wrote a note.")
        return True
    ctx.say("It did not write a usable note.")
    return ctx.choose("What now?", [("drop", "Do not use it"), ("keep", "Keep it as not verified")], "drop") == "keep"


def sec_context(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    row = {**settings.CONTEXT_KEEPER_DEFAULTS, **(ctx.settings.get("context_keeper") or {})}
    ctx.say("A chat that is never cleared is sent to the model again, in full, with every message.")
    ctx.say("The context keeper saves a chat as a short note after 5 quiet minutes, then clears it.")
    ctx.say("You can bring a saved chat back with a button. This applies to everyone set up here.")
    if not ctx.confirm("Turn on the context keeper?", default=False):
        ctx.settings["context_keeper"] = {**row, "enabled": False}
        ctx.save_settings()
        return True
    writer, writer_model, command = _ask_writer(ctx, "Who writes the notes?", "", [])
    if writer != "none" and not _note_test(ctx, writer, writer_model, command):
        writer, writer_model = "none", ""
    backup, backup_model = "none", ""
    if writer != "none":
        backup, backup_model, command = _ask_writer(ctx, "A second writer, if the first one fails?", writer, command)
        if backup != "none" and not _note_test(ctx, backup, backup_model, command):
            backup, backup_model = "none", ""
    if writer == "none":
        ctx.say("Notes are plain extracts. The Compress button is not shown, because it needs a writer.")
    known = str((ctx.settings.get("brain") or {}).get("context", ""))
    auto = apply_config.auto_budget(int(known) if known.isdigit() else None)
    ctx.say("The budget is how much of a chat you want to send with each message. It should be under the model's")
    ctx.say("context size and well under your provider's limit for each minute.")
    size = int(ctx.ask("Working budget in tokens", default=str(auto), check=_budget_check))
    side: list[str] = []
    if "openrouter" in ((ctx.settings.get("brain") or {}).get("providers") or []):
        ctx.say("Hermes also uses a model for chat titles, a background review and compression. They can use other")
        ctx.say("free OpenRouter models, so they do not use up the limits of your main one.")
        side = _split(ctx.ask("Free models for these, best first, with commas (optional)", optional=True, check=_side_models_check))
    ctx.settings["context_keeper"] = {
        "enabled": True, "writer": writer, "writer_model": writer_model,
        "backup_writer": backup, "backup_model": backup_model,
        "command": command if "command" in (writer, backup) else [],
        "working_tokens": 0 if size == auto else size, "side_models": side,
    }
    ctx.save_settings()
    ctx.say("Run the finish section to copy the plugin, then restart the Hermes gateway.")
    return True


def _budget_check(value: str) -> str | None:
    if value.isdigit() and int(value) >= settings.MIN_WORKING_TOKENS:
        return None
    return f"Use a whole number from {settings.MIN_WORKING_TOKENS}."


# ---------- 9. board ----------

def sec_board(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    if not H.which("tailscale"):
        ctx.say("Tailscale is needed on this computer and on each phone. Install it from tailscale.com and sign in on both.")
        return False
    ctx.say("The board starts at sign-in and is published with tailscale serve (never funnel):")
    for row in ctx.people():
        ctx.say("  " + " ".join(board_service.serve_argv(row["slug"])))
    if not ctx.confirm("Set up the board services and tailscale serve now?", default=True):
        return False
    return board_service.main(["install"] + (["--dry-run"] if ctx.dry_run else []), runner=ctx.runner) == 0


# ---------- 10. schedules (times can be changed here) ----------

def sec_schedules(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    ctx.say("Times are in each person's time zone. A run is missed if the computer is asleep or signed out at that time.")
    if ctx.confirm("Change any of the times? Press Enter to keep the defaults", default=False):
        for index, row in enumerate(ctx.people()):
            ctx.say(f"Times for {row['name']}")
            custom = dict(row.get("schedule") or {})
            for job in schedules.JOBS:
                current = schedules.time_for(row, index, job)
                value = ctx.ask(f"  {job.name} time (HH:MM)", default=current, check=lambda v: None if schedules.C.HHMM.match(v) else "Use HH:MM, for example 06:30.")
                if value != current:
                    custom[job.name] = value
                elif job.name in custom:
                    del custom[job.name]
            row["schedule"] = custom
        ctx.save_settings()
    for index, row in enumerate(ctx.people()):
        for job in schedules.JOBS:
            ctx.say(f"  {row['name']}: {job.name} at {schedules.time_for(row, index, job)}")
    if not ctx.confirm("Create these schedules now?", default=True):
        return False
    return schedules.main(["--dry-run"] if ctx.dry_run else [], runner=ctx.runner) == 0


# ---------- 11. finish ----------

def sec_finish(ctx: Ctx) -> bool:
    if not require_people(ctx):
        return False
    if ctx.confirm("Copy the skills and settings into each profile, and apply the Hermes settings now?", default=True):
        if sync.main(["--dry-run"] if ctx.dry_run else []) != 0:
            ctx.say("Copying reported a problem. See the messages above.")
        if apply_config.main(["--dry-run"] if ctx.dry_run else [], runner=ctx.runner) != 0:
            ctx.say("Some Hermes settings were not applied. See the messages above.")
        keeper = ctx.settings.get("context_keeper") or {}
        if keeper.get("enabled") and ctx.settings.get("brain"):
            guard = [C.venv_python(), REPO / "scripts" / "ops" / "check_free_models.py"]
            if ctx.run([str(a) for a in guard]) != 0:
                ctx.say("A model in the Hermes settings did not pass the model check. See the messages above.")
                return False
    ctx.say("\nWhat is set up:")
    for name in SECTION_ORDER[:-1]:
        status = ctx.state["done"].get(name, {}).get("status", "not yet")
        ctx.say(f"  {name}: {status}")
    ctx.say("\nNot started by this flow: the Hermes gateway. Verified on deployment (see the README status table).")
    ctx.say("Start each profile's gateway as the Hermes Agent docs describe. This flow does not start it.")
    return True


# ---------- uninstall ----------

def uninstall(ctx: Ctx) -> bool:
    """Stop and remove the board services and the schedules this setup created. Data and keys stay."""
    hermes = H.find_hermes()
    ctx.say("This removes the board services and the scheduled jobs. Your data, keys, settings and skills stay.")
    ctx.say("tailscale serve settings are not changed here, because a reset would also remove any others you have.")
    if ctx.ask("Type 'remove' to continue, or press Enter to cancel", default="cancel") != "remove":
        ctx.say("Cancelled. Nothing was removed.")
        return False
    for row in ctx.people():
        slug = row["slug"]
        board_service.main(["remove"] + (["--dry-run"] if ctx.dry_run else []), runner=ctx.runner)
        for job in schedules.JOBS:
            if hermes is None:
                ctx.say(f"Hermes Agent not found: remove {slug}'s {job.name} job by hand.")
                break
            ctx.run([hermes, "-p", slug, "cron", "remove", job.name], may_fail=True)
        ctx.say(f"To turn off the publishing for {slug}, run: tailscale serve --https={row['board_https_port']} off")
    ctx.say("\nWhere your data is kept:")
    for row in ctx.people():
        ctx.say(f"  {row['name']}: {C.profile_dir(row['slug'])}")
    ctx.say(f"  settings and setup state: {C.assistant_dir()}")
    if not ctx.dry_run:
        for name in ("board", "schedules"):
            ctx.state["done"].pop(name, None)
        store.save_state(ctx.state)
    return True


SECTIONS: dict[str, Callable[[Ctx], bool]] = {
    "check": sec_check,
    "people": sec_people,
    "voice": sec_voice,
    "brain": sec_brain,
    "telegram": sec_telegram,
    "mail": sec_mail,
    "calendar": sec_calendar,
    "overflow": sec_overflow,
    "context": sec_context,
    "board": sec_board,
    "schedules": sec_schedules,
    "finish": sec_finish,
}
SECTION_ORDER = ["check", "people", "voice", "brain", "telegram", "mail", "calendar", "overflow", "context", "board", "schedules", "finish"]
