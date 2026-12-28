"""Ops scripts: sync, config, schedules, mail repair, services, board, healthcheck.

Every test uses a temp Hermes home and a fake runner. No test runs hermes,
tailscale or systemctl, and none reads a real .env.
"""

from __future__ import annotations

import json
import plistlib
import re
import socket
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

OPS = Path(__file__).resolve().parents[2] / "scripts" / "ops"
sys.path.insert(0, str(OPS))

import apply_config  # noqa: E402
import board_service  # noqa: E402
import common  # noqa: E402
import healthcheck  # noqa: E402
import repair_himalaya  # noqa: E402
import schedules  # noqa: E402
import services  # noqa: E402
import sync  # noqa: E402

PEOPLE = [
    ("person1", "Alex", "Echo", "America/New_York", '["articles"]'),
    ("person2", "Sam", "Nova", "Europe/Berlin", '["news"]'),
]


class Fake:
    """Records every call. `listing` is what `cron list` prints."""

    def __init__(self, listing: str = "", code: int = 0):
        self.calls: list[list[str]] = []
        self.listing = listing
        self.code = code

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        stdout = self.listing if "list" in argv else ""
        return SimpleNamespace(returncode=self.code, stdout=stdout, stderr="")


def make_home(tmp_path: Path, monkeypatch, people: int = 2, ports=(8781, 8782)) -> Path:
    hermes = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(hermes))
    monkeypatch.setenv("HERMES_BIN", "hermes-fake")
    monkeypatch.delenv("BOARD_PORT", raising=False)
    blocks = []
    for index, (slug, name, bot, tz, sections) in enumerate(PEOPLE[:people]):
        blocks.append(
            f'[[people]]\nslug = "{slug}"\nname = "{name}"\naddress = "{name}"\n'
            f'bot_name = "{bot}"\ntimezone = "{tz}"\ndigest_sections = {sections}\n'
            f"board_port = {ports[index]}\n"
        )
    settings = tmp_path / "assistant.toml"
    settings.write_text('[general]\nlanguage = "en"\n\n' + "\n".join(blocks) + '\n[overflow]\nhelper = "none"\n', encoding="utf-8")
    monkeypatch.setenv("ASSISTANT_SETTINGS", str(settings))
    for slug, *_ in PEOPLE[:people]:
        common.profile_dir(slug).mkdir(parents=True, exist_ok=True)
        source = common.assistant_dir() / "profiles" / slug
        source.mkdir(parents=True, exist_ok=True)
        (source / "SOUL.md").write_text(f"# Voice for {slug}\n", encoding="utf-8")
        (source / "digest-topics.md").write_text("topics\n", encoding="utf-8")
        (source / "writing-topics.md").write_text("writing\n", encoding="utf-8")
    venv = common.venv_python()
    venv.parent.mkdir(parents=True, exist_ok=True)
    venv.write_text("", encoding="utf-8")
    return hermes


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------- sync ----------

def test_sync_copies_skills_and_points_python_at_the_venv(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    assert sync.main([]) == 0
    skills = common.profile_dir("person1") / "skills"
    assert (skills / "board").is_dir()
    bare = re.compile(r"(?<![\w./-])python(?= (?:\.\./)?scripts/)")
    copied = [p.read_text(encoding="utf-8") for p in skills.rglob("*.md")]
    assert not [t for t in copied if bare.search(t)]
    assert any(common.python_cmd() + " ../scripts/" in t for t in copied)
    source = [p.read_text(encoding="utf-8") for p in (common.REPO / "hermes" / "skills").rglob("*.md")]
    assert any(bare.search(t) for t in source), "the repo copy must stay unchanged"


def test_rewrite_python_only_touches_script_calls():
    text = "run `python ../scripts/a.py`, then python scripts/b.py. Not mypython ../scripts/x"
    out = sync.rewrite_python(text)
    assert out.count(common.python_cmd()) == 2
    assert "mypython ../scripts/x" in out


def test_sync_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    assert sync.main(["--dry-run"]) == 0
    assert not (common.profile_dir("person1") / "skills").exists()
    assert "would copy skill" in capsys.readouterr().out


def test_sync_never_touches_env_memory_or_config(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    profile = common.profile_dir("person1")
    keep = {
        profile / ".env": "FAKE_KEY=1\n",
        profile / "config.yaml": "model: x\n",
        profile / "memories" / "note.md": "remember\n",
        profile / "himalaya.toml": "kept = true\n",
    }
    for path, text in keep.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    sync.main([])
    for path, text in keep.items():
        assert path.read_text(encoding="utf-8") == text, path.name
    assert (profile / "SOUL.md").read_text(encoding="utf-8").startswith("# Voice for person1")
    assert (profile / "workspace" / "digest" / "topics.md").exists()
    assert (profile / "workspace" / "writing" / "topics-profile.md").exists()


def test_sync_warns_when_soul_is_missing(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    (common.assistant_dir() / "profiles" / "person2" / "SOUL.md").unlink()
    assert sync.main([]) == 1
    assert "no SOUL.md for person2" in capsys.readouterr().out


def test_sync_skips_handoff_with_one_person(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch, people=1, ports=(8781,))
    sync.main([])
    assert not (common.profile_dir("person1") / "skills" / "handoff").exists()


def test_sync_reports_a_missing_profile(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    import shutil
    shutil.rmtree(common.profile_dir("person2"))
    assert sync.main([]) == 1
    assert "profile person2 not found" in capsys.readouterr().out


# ---------- apply_config ----------

def test_apply_config_uses_argument_lists_and_one_deny_list():
    commands = apply_config.build_commands("hermes-fake")
    assert all(isinstance(argv, list) and argv[0] == "hermes-fake" for _, argv in commands)
    deny = [argv[-1] for _, argv in commands if argv[-2] == "approvals.deny"]
    assert len(deny) == 2
    assert json.loads(deny[0]) == apply_config.deny_globs()
    assert "*--yolo*" in json.loads(deny[0])


def test_apply_config_sets_each_persons_zone_and_default_profile_last(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    commands = apply_config.build_commands("hermes-fake")
    zones = {argv[2]: argv[-1] for _, argv in commands if argv[-2] == "timezone"}
    assert zones == {"person1": "America/New_York", "person2": "Europe/Berlin"}
    assert commands[-1][1] == ["hermes-fake", "config", "set", "gateway.multiplex_profiles", "true"]


def test_apply_config_dry_run_runs_nothing(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    assert apply_config.main(["--dry-run"]) == 0
    assert "would run" in capsys.readouterr().out


def test_stt_prompt_has_no_colons():
    assert ":" not in apply_config.stt_prompt({"name": "Al:ex", "interests": ["ai: tools"]})


# ---------- context keeper ----------

def turn_on_keeper(tmp_path, body: str = "", brain: str = "") -> None:
    path = tmp_path / "assistant.toml"
    path.write_text(path.read_text(encoding="utf-8") + f"\n[context_keeper]\nenabled = true\n{body}\n{brain}", encoding="utf-8")


def keeper_values(commands, slug="person1") -> dict[str, str]:
    return {argv[-2]: argv[-1] for who, argv in commands if who == slug and "set" in argv}


def test_context_keeper_is_off_by_default(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    sync.main([])
    assert not (common.profile_dir("person1") / "plugins").exists()
    commands = apply_config.build_commands("hermes-fake")
    assert not [argv for _, argv in commands if "plugins" in argv]
    new_keys = ("context_keeper", "compression", "hooks", "plugins", "auxiliary", "providers")
    assert not [key for key in keeper_values(commands) if key.startswith(new_keys)]


def test_sync_copies_the_plugin_when_on_and_leaves_other_plugins(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    turn_on_keeper(tmp_path)
    other = common.profile_dir("person1") / "plugins" / "someone-elses" / "plugin.yaml"
    other.parent.mkdir(parents=True)
    other.write_text("name: someone-elses\n", encoding="utf-8")
    sync.main(["--dry-run"])
    assert not (common.profile_dir("person1") / "plugins" / "context-keeper").exists()
    sync.main([])
    for slug in ("person1", "person2"):
        folder = common.profile_dir(slug) / "plugins" / "context-keeper"
        assert {p.name for p in folder.iterdir()} == {"plugin.yaml", "__init__.py", "keeper.py"}
    assert other.is_file()


def test_apply_config_enables_the_plugin_without_replacing_the_list(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    turn_on_keeper(tmp_path, 'writer = "claude"\nwriter_model = "claude-haiku-5-5"')
    commands = apply_config.build_commands("hermes-fake")
    assert ("person1", ["hermes-fake", "-p", "person1", "plugins", "enable", "context-keeper"]) in commands
    values = keeper_values(commands)
    assert "plugins.enabled" not in values
    assert values["context_keeper.writer"] == "claude" and values["context_keeper.backup_model"] == "default"
    assert values["context_keeper.budgets.default.working"] == "128000"
    assert values["compression.threshold_tokens"] == "160000"
    assert values["compression.proactive_prune_tokens"] == "64000"
    assert values["hooks.output_spill.max_chars"] == "24000"
    assert not [key for key in values if key.startswith(("auxiliary.", "providers.", "plugins."))]
    assert all(value for value in values.values()), "an empty value may be refused by config set"


def test_budget_follows_a_small_model_and_the_persons_own_number(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    turn_on_keeper(tmp_path, brain='[brain]\ncontext = "65536"\n')
    assert keeper_values(apply_config.build_commands("h"))["context_keeper.budgets.default.working"] == "49152"
    path = tmp_path / "assistant.toml"
    path.write_text(path.read_text(encoding="utf-8").replace("enabled = true", "enabled = true\nworking_tokens = 30000"), encoding="utf-8")
    monkeypatch.setattr(common.settings, "_cache", None)  # two writes can share one file time
    assert keeper_values(apply_config.build_commands("h"))["context_keeper.budgets.default.working"] == "30000"


def test_a_typed_model_gets_a_grant_for_that_model_only(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    turn_on_keeper(tmp_path, 'writer = "model"\nwriter_model = "vendor/small:free"')
    values = keeper_values(apply_config.build_commands("h"))
    assert values["plugins.entries.context-keeper.llm.allow_model_override"] == "true"
    assert json.loads(values["plugins.entries.context-keeper.llm.allowed_models"]) == ["vendor/small:free"]


def test_side_models_pass_the_free_only_check(tmp_path, monkeypatch):
    from lib.free_models import check_config

    make_home(tmp_path, monkeypatch)
    turn_on_keeper(tmp_path, 'side_models = ["a/one:free", "b/two:free"]')
    config: dict = {}
    for key, value in keeper_values(apply_config.build_commands("h")).items():
        if not key.startswith(("auxiliary.", "providers.")):
            continue
        node = config
        *path, last = key.split(".")
        for part in path:
            node = node.setdefault(part, {})
        node[last] = json.loads(value) if value[0] == "[" else value
    assert config["auxiliary"]["compression"]["fallback_chain"] == [{"provider": "openrouter", "model": "b/two:free"}]
    assert config["providers"]["openrouter-free"]["extra_body"]["models"] == ["b/two:free"]
    assert check_config(config) == []


def test_turning_the_keeper_off_disables_an_installed_plugin(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    (common.profile_dir("person1") / "plugins" / "context-keeper").mkdir(parents=True)
    commands = [argv for _, argv in apply_config.build_commands("h") if "plugins" in argv]
    assert commands == [["h", "-p", "person1", "plugins", "disable", "context-keeper"]]


# ---------- schedules ----------

def test_schedules_one_person_creates_all_seven(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch, people=1, ports=(8781,))
    fake = Fake()
    assert schedules.main([], runner=fake) == 0
    creates = [c for c in fake.calls if "create" in c]
    assert len(creates) == len(schedules.JOBS) == 7
    first = creates[0]
    assert first[first.index("--interpreter") + 1] == str(common.venv_python())
    assert "--deliver" in first and first[first.index("--deliver") + 1] == "local"


def test_schedules_second_person_runs_a_few_minutes_later(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    fake = Fake()
    schedules.main([], runner=fake)
    expr = {}
    for call in fake.calls:
        if "create" in call:
            expr[(call[2], call[call.index("--name") + 1])] = call[call.index("create") + 1]
    assert expr[("person1", "digest-prepare")] == "0 6 * * *"
    assert expr[("person2", "digest-prepare")] == "8 6 * * *"
    assert expr[("person2", "topics-weekly")] == "5 10 * * 1"
    assert expr[("person1", "digest-reset-seen")] == "0 3 1 */2 *"


def test_schedules_skip_jobs_that_exist(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch, people=1, ports=(8781,))
    listing = "digest-prepare\nbrief-full  (enabled)\n"
    fake = Fake(listing=listing)
    schedules.main([], runner=fake)
    created = [c[c.index("--name") + 1] for c in fake.calls if "create" in c]
    assert "digest-prepare" not in created and "brief-full" not in created
    assert len(created) == 5


def test_schedules_do_not_match_a_longer_name():
    assert not schedules.has_job("digest-prepare-old\n", "digest-prepare")
    assert schedules.has_job("  digest-prepare  \n", "digest-prepare")


def test_schedules_create_nothing_when_listing_fails(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    fake = Fake(code=1)
    assert schedules.main([], runner=fake) == 1
    assert not [c for c in fake.calls if "create" in c]


def test_schedule_time_rules():
    row = {"schedule": {"brief-full": "07:05"}}
    assert schedules.time_for(row, 0, schedules.JOBS[2]) == "07:05"
    with pytest.raises(ValueError):
        schedules.time_for({"schedule": {"brief-full": "7:5"}}, 0, schedules.JOBS[2])
    assert schedules.add_minutes("23:58", 8) == "00:06"


# ---------- repair_himalaya ----------

def write_env(profile: Path, lines: list[str]) -> None:
    profile.mkdir(parents=True, exist_ok=True)
    (profile / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_repair_himalaya_writes_both_mailboxes_and_prints_no_addresses(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    secret = "ab" * 8  # built at run time, not a literal
    write_env(common.profile_dir("person1"), [
        "GMAIL_ADDRESS=alex@example.com",
        f"GMAIL_APP_PASSWORD={secret}",
        "GMAIL_PROFESSIONAL_ADDRESS=alex.work@example.com",
        f"GMAIL_PROFESSIONAL_APP_PASSWORD={secret}",
    ])
    assert repair_himalaya.main([]) == 0
    out = capsys.readouterr().out
    assert "example.com" not in out and secret not in out
    target = common.profile_dir("person1") / "himalaya.toml"
    text = target.read_text(encoding="utf-8")
    assert secret not in text
    data = tomllib.loads(text)
    assert data["accounts"]["personal"]["default"] is True
    assert data["accounts"]["professional"]["default"] is False
    assert data["accounts"]["personal"]["folder"]["alias"]["drafts"] == "[Gmail]/Drafts"
    assert data["accounts"]["professional"]["backend"]["auth"]["cmd"].endswith("print_env.py GMAIL_PROFESSIONAL_APP_PASSWORD")
    if sys.platform != "win32":
        assert target.stat().st_mode & 0o777 == 0o600


def test_repair_himalaya_with_no_env_writes_nothing(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    assert repair_himalaya.main([]) == 0  # mail is optional, so this is a warning
    assert not (common.profile_dir("person1") / "himalaya.toml").exists()
    assert "Mail stays off" in capsys.readouterr().out


def test_repair_himalaya_rejects_a_bad_address(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    write_env(common.profile_dir("person1"), ['GMAIL_ADDRESS="not an address"'])
    assert repair_himalaya.main([]) == 1
    assert not (common.profile_dir("person1") / "himalaya.toml").exists()


def test_repair_himalaya_dry_run_writes_nothing(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    write_env(common.profile_dir("person1"), ["GMAIL_ADDRESS=alex@example.com"])
    assert repair_himalaya.main(["--dry-run"]) == 0
    assert not (common.profile_dir("person1") / "himalaya.toml").exists()


# ---------- services ----------

SVC = services.Service(
    label="hermes-assistant-board-person1",
    argv=["C:/h/assistant/venv/Scripts/python.exe", "C:/h/profiles/person1/scripts/board.py", "serve"],
    workdir=Path("C:/h/profiles/person1"),
)


def all_text(p: services.Plan) -> str:
    parts = [text for text in p.files.values()]
    parts += [" ".join(argv) for argv, _ in p.commands]
    return "\n".join(parts)


def test_windows_install_uses_pythonw_and_schtasks_lists():
    p = services.plan("install", SVC, system="windows")
    argv, _ = p.commands[0]
    assert argv[:2] == ["schtasks", "/Create"]
    assert argv[argv.index("/TN") + 1] == SVC.label
    tr = argv[argv.index("/TR") + 1]
    assert "pythonw.exe" in tr and "python.exe" not in tr.replace("pythonw.exe", "")
    assert "ONLOGON" in argv


@pytest.mark.parametrize("action, verb", [("start", "/Run"), ("stop", "/End"), ("status", "/Query"), ("remove", "/Delete")])
def test_windows_actions(action, verb):
    p = services.plan(action, SVC, system="windows")
    assert any(verb in argv for argv, _ in p.commands)


def test_macos_install_writes_a_launch_agent(tmp_path):
    p = services.plan("install", SVC, system="macos", home=tmp_path)
    (unit, text), = p.files.items()
    assert unit == tmp_path / "Library" / "LaunchAgents" / f"{SVC.label}.plist"
    body = plistlib.loads(text.encode("utf-8"))
    assert body["ProgramArguments"] == SVC.argv and body["Label"] == SVC.label
    assert any(argv[:2] == ["launchctl", "bootstrap"] for argv, _ in p.commands)
    removal = services.plan("remove", SVC, system="macos", home=tmp_path)
    assert unit in removal.remove
    assert all(may_fail for argv, may_fail in removal.commands if argv[1] == "bootout")


def test_linux_install_writes_a_user_unit(tmp_path):
    p = services.plan("install", SVC, system="linux", home=tmp_path)
    (unit, text), = p.files.items()
    assert unit == tmp_path / ".config" / "systemd" / "user" / f"{SVC.label}.service"
    assert f"WorkingDirectory={SVC.workdir}" in text
    assert 'ExecStart="C:/h/assistant/venv/Scripts/python.exe"' in text
    assert ["systemctl", "--user", "enable", "--now", f"{SVC.label}.service"] in [a for a, _ in p.commands]
    assert unit in services.plan("remove", SVC, system="linux", home=tmp_path).remove


def test_no_plan_mentions_funnel():
    for system in ("windows", "macos", "linux"):
        for action in services.ACTIONS:
            assert "funnel" not in all_text(services.plan(action, SVC, system=system, home=Path("/tmp-not-used"))).lower()


def test_execute_dry_run_writes_and_runs_nothing(tmp_path):
    p = services.plan("install", SVC, system="linux", home=tmp_path)
    fake = Fake()
    services.execute(p, dry_run=True, runner=fake)
    assert not fake.calls
    assert not any(path.exists() for path in p.files)


def test_serve_argv_is_tailscale_serve_on_the_local_port(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch)
    argv = board_service.serve_argv("person2")
    assert argv[:2] == ["tailscale", "serve"]
    assert argv[-1] == f"http://127.0.0.1:{common.board_port('person2')}"
    assert "funnel" not in argv


def test_board_service_dry_run_installs_nothing(tmp_path, monkeypatch, capsys):
    make_home(tmp_path, monkeypatch)
    fake = Fake()
    assert board_service.main(["install", "--dry-run"], runner=fake) == 0
    assert not fake.calls


# ---------- healthcheck ----------

def test_healthcheck_starts_only_the_board_that_is_down(tmp_path, monkeypatch):
    with socket.socket() as up:
        up.bind(("127.0.0.1", 0))
        up.listen(1)
        make_home(tmp_path, monkeypatch, ports=(up.getsockname()[1], free_port()))
        fake = Fake()
        assert healthcheck.main([], runner=fake) == 0
    assert len(fake.calls) == 1
    log = (common.assistant_dir() / "logs" / "healthcheck.log").read_text(encoding="utf-8")
    assert "board person1: up" in log
    assert "board person2: down, start requested" in log


def test_healthcheck_always_exits_zero_even_when_start_fails(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch, ports=(free_port(), free_port()))
    assert healthcheck.main([], runner=Fake(code=1)) == 0
    log = (common.assistant_dir() / "logs" / "healthcheck.log").read_text(encoding="utf-8")
    assert "start failed" in log


def test_healthcheck_logs_state_not_message_text(tmp_path, monkeypatch):
    make_home(tmp_path, monkeypatch, ports=(free_port(), free_port()))
    monkeypatch.setattr(common, "board_port", lambda slug: (_ for _ in ()).throw(RuntimeError("secret text")))
    assert healthcheck.main([], runner=Fake()) == 0
    log = (common.assistant_dir() / "logs" / "healthcheck.log").read_text(encoding="utf-8")
    assert "check error (RuntimeError)" in log and "secret text" not in log


# ---------- whole folder ----------

def test_ops_scripts_never_use_a_shell():
    for path in OPS.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "shell=True" not in text and "os.system" not in text, path.name


def test_deny_list_file_has_entries():
    assert len(apply_config.deny_globs()) >= 20
