"""Ask-only overflow queue. Flags are fixed. Profile comes from the script path."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import settings
from .clock import use_person
from .settings import MODEL_RE
from .lockfile import ExclusiveFileLock, LockBusy
from .profile import ProfileError
from .profile import hermes_home as profile_hermes_home


FORBIDDEN_FLAGS = (
    "--force",
    "--yolo",
    "--dangerously-skip-permissions",
)
KNOWN_SUBMIT_FLAGS = {
    "--tool",
    "--prompt-file",
    "--workspace",
    "--job",
    "--kind",
    "--followup",
    "--meta-file",
    "--input-file",
    "--brief",
    "submit",
    "status",
    "worker",
    "compact",
}
WRITING_KINDS = (
    "email-draft",
    "essay",
    "article",
    "post-draft",
    "unslop",
    "revise",
)
OVERFLOW_KINDS = (
    "research",
    "meeting-brief",
    "agenda",
    "decision",
    "tools",
    "topics",
    *WRITING_KINDS,
)
LANE_ASK = "ask"
LANE_SCRAPE = "scrape"
DELIVER_TELEGRAM = "telegram"
DELIVER_HOLD = "hold"
# Environment variable first, then assistant.toml [overflow], then None (the tool's own default).
MODEL_ENV = {
    "collect": "OVERFLOW_SCRAPE_MODEL",
    "write": "OVERFLOW_WRITE_MODEL",
    "polish": "OVERFLOW_UNSLOP_MODEL",
}
MODEL_SETTING = {"collect": "collect_model", "write": "write_model", "polish": "polish_model"}
TELEGRAM_LIMIT = 4096
DEFAULT_TIMEOUT_SEC = 15 * 60
PURGE_AFTER = timedelta(hours=24)
CMD_ARGV_LIMIT = 8000
OTHER_ARGV_LIMIT = 30000


class OverflowError(ValueError):
    pass


def job_profile_dir(job: dict[str, Any]) -> Path:
    name = str(job.get("profile") or "").strip()
    if not name:
        raise OverflowError("job is missing profile")
    return hermes_home() / "profiles" / name


def hermes_home() -> Path:
    try:
        return profile_hermes_home()
    except ProfileError as exc:
        raise OverflowError(str(exc)) from exc


def overflow_root() -> Path:
    path = hermes_home() / "overflow"
    path.mkdir(parents=True, exist_ok=True)
    return path


def profile_overflow_dir(profile: str) -> Path:
    path = overflow_root() / profile
    (path / "jobs").mkdir(parents=True, exist_ok=True)
    (path / "results").mkdir(parents=True, exist_ok=True)
    return path


def lock_path() -> Path:
    return overflow_root() / "worker.lock"


def guard_args(argv: list[str]) -> None:
    for arg in argv:
        if arg in FORBIDDEN_FLAGS:
            raise OverflowError(f"forbidden flag: {arg}")
        if arg.startswith("--") and arg.split("=")[0] not in KNOWN_SUBMIT_FLAGS:
            raise OverflowError(f"unknown flag: {arg}")


def cursor_bin() -> str:
    explicit = os.environ.get("OVERFLOW_CURSOR_BIN")
    if explicit:
        return explicit
    found = shutil.which("agent") or shutil.which("cursor-agent")
    local = os.environ.get("LOCALAPPDATA", "")
    if not found and os.name == "nt" and local:
        for candidate in (
            Path(local) / "cursor-agent" / "agent.cmd",
            Path(local) / "cursor-agent" / "agent.exe",
            Path(local) / "Programs" / "cursor" / "resources" / "app" / "bin" / "cursor-agent.exe",
        ):
            if candidate.is_file():
                return str(candidate)
    if not found:
        raise OverflowError("Cursor CLI not found; set OVERFLOW_CURSOR_BIN")
    return found


def claude_bin() -> str:
    explicit = os.environ.get("OVERFLOW_CLAUDE_BIN")
    if explicit:
        return explicit
    found = shutil.which("claude")
    if not found:
        raise OverflowError("claude not found; set OVERFLOW_CLAUDE_BIN")
    return found


def load_allowlist(path: Path) -> list[Path]:
    if not path.is_file():
        return []
    rows: list[Path] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rows.append(Path(line).resolve())
    return rows


def assert_workspace(workspace: str | None, allowlist: list[Path]) -> Path:
    if not workspace:
        raise OverflowError("cursor jobs need --workspace")
    target = Path(workspace).resolve()
    if not allowlist:
        raise OverflowError("cursor workspace allowlist is empty")
    for allowed in allowlist:
        try:
            target.relative_to(allowed)
            return target
        except ValueError:
            continue
    raise OverflowError(f"workspace is not allowlisted: {target}")


def model_for(job: str) -> str | None:
    value = os.environ.get(MODEL_ENV[job]) or settings.overflow_setting(MODEL_SETTING[job], "")
    if not value:
        return None
    if not MODEL_RE.match(value):
        raise OverflowError(f"bad model name for {job}")
    return value


def helper_on() -> bool:
    """Research and writing need the Claude Code helper, set up in the setup flow."""
    return settings.overflow_setting("helper") == "claude"


def polish_tool() -> str:
    return settings.overflow_setting("polish")


def _model_args(model: str | None) -> list[str]:
    return ["--model", model] if model else []


def claude_argv(model: str | None = None) -> list[str]:
    return [
        claude_bin(),
        "-p",
        *_model_args(model or model_for("write")),
        "--permission-mode",
        "dontAsk",
        "--tools",
        "Read,Grep,Glob,WebSearch,WebFetch",
        "--allowedTools",
        "WebSearch",
        "WebFetch",
        "--disallowedTools",
        "Edit,Write,Bash",
        "--max-turns",
        "30",
        "--output-format",
        "text",
    ]


def scrape_argv(model: str | None = None) -> list[str]:
    return [
        claude_bin(),
        "-p",
        *_model_args(model or model_for("collect")),
        "--permission-mode",
        "dontAsk",
        "--tools",
        "Read,Grep,Glob,WebSearch,WebFetch,Bash,Skill",
        "--allowedTools",
        "WebSearch",
        "WebFetch",
        "Bash(scrapling extract:*)",
        "Bash(agent-reach:*)",
        "Bash(curl -s https://r.jina.ai/*)",
        "Bash(yt-dlp --dump-json:*)",
        "Bash(yt-dlp -j:*)",
        "--disallowedTools",
        "Edit,Write,NotebookEdit",
        "--max-turns",
        "40",
        "--output-format",
        "text",
    ]


def claude_polish_argv(model: str | None = None) -> list[str]:
    """Claude Code as the polish pass: read-only, run in the staged folder, prompt on stdin."""
    return [
        claude_bin(),
        "-p",
        *_model_args(model or model_for("polish")),
        "--permission-mode",
        "dontAsk",
        "--tools",
        "Read,Grep,Glob",
        "--disallowedTools",
        "Edit,Write,Bash,WebFetch,WebSearch",
        "--max-turns",
        "30",
        "--output-format",
        "text",
    ]


def unslop_dir() -> Path:
    explicit = os.environ.get("UNSLOP_SKILL_DIR")
    if explicit:
        path = Path(explicit)
    else:
        path = Path.home() / ".claude" / "skills" / "unslop"
    path = path.resolve()
    if not (path / "SKILL.md").is_file():
        raise OverflowError(f"unslop skill missing SKILL.md at {path}")
    return path


def stage_unslop_workspace(scratch: Path, job_id: str, draft: str) -> Path:
    """Copy the unslop skill into an isolated scratch folder and write draft.md."""
    dest = scratch / f"unslop-{job_id}"
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
        if dest.exists():
            shutil.rmtree(dest)
    ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".DS_Store")
    shutil.copytree(unslop_dir(), dest, ignore=ignore)
    text = draft if draft.endswith("\n") else draft + "\n"
    (dest / "draft.md").write_text(text, encoding="utf-8")
    return dest


def cursor_argv(prompt: str, workspace: Path, model: str | None = None) -> list[str]:
    argv = [
        cursor_bin(),
        "-p",
        "--mode=ask",
        "--trust",
    ]
    if model:
        argv.extend(["--model", model])
    argv.extend(
        [
            "--workspace",
            str(workspace),
            "--output-format",
            "text",
            prompt,
        ]
    )
    return argv


def argv_length(argv: list[str]) -> int:
    if not argv:
        return 0
    return sum(len(str(arg)) for arg in argv) + (len(argv) - 1)


def guard_argv_length(argv: list[str]) -> None:
    if not argv:
        return
    binary = Path(str(argv[0]))
    suffix = binary.suffix.lower()
    limit = CMD_ARGV_LIMIT if suffix in {".cmd", ".bat"} else OTHER_ARGV_LIMIT
    if argv_length(argv) > limit:
        raise OverflowError(f"command line too long for {binary.name}")


def reject_command_flags(argv: list[str]) -> None:
    for arg in argv:
        name = arg.split("=", 1)[0]
        if name in FORBIDDEN_FLAGS:
            raise OverflowError(f"forbidden flag: {arg}")


def new_job(
    *,
    profile: str,
    tool: str,
    prompt: str,
    workspace: str | None = None,
    lane: str = LANE_ASK,
    kind: str | None = None,
    model: str | None = None,
    deliver_mode: str = DELIVER_TELEGRAM,
    followup: str | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if tool not in {"claude", "cursor"}:
        raise OverflowError("tool must be claude or cursor")
    if lane not in {LANE_ASK, LANE_SCRAPE}:
        raise OverflowError("lane must be ask or scrape")
    if deliver_mode not in {DELIVER_TELEGRAM, DELIVER_HOLD}:
        raise OverflowError("deliver_mode must be telegram or hold")
    if kind is not None and kind not in OVERFLOW_KINDS:
        raise OverflowError(f"kind must be one of {', '.join(OVERFLOW_KINDS)}")
    if kind in WRITING_KINDS and tool != "claude":
        raise OverflowError("writing kinds require --tool claude")
    job_id = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "id": job_id,
        "profile": profile,
        "tool": tool,
        "prompt": prompt,
        "workspace": workspace,
        "lane": lane,
        "kind": kind,
        "model": model,
        "deliver_mode": deliver_mode,
        "followup": followup,
        "meta": meta,
        "state": "queued",
        "queued_at": now,
        "started_at": None,
        "finished_at": None,
        "delivered_at": None,
        "result_path": None,
        "draft_path": None,
        "stage2_error": None,
        "error": None,
    }
    path = profile_overflow_dir(profile) / "jobs" / f"{job_id}.json"
    path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")
    return job


def job_path(profile: str, job_id: str) -> Path:
    return profile_overflow_dir(profile) / "jobs" / f"{job_id}.json"


def read_job(profile: str, job_id: str) -> dict[str, Any]:
    path = job_path(profile, job_id)
    return json.loads(path.read_text(encoding="utf-8"))


def write_job(job: dict[str, Any]) -> None:
    path = job_path(job["profile"], job["id"])
    path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")


def list_jobs(profile: str) -> list[dict[str, Any]]:
    folder = profile_overflow_dir(profile) / "jobs"
    jobs = []
    for path in folder.glob("*.json"):
        jobs.append(json.loads(path.read_text(encoding="utf-8")))
    jobs.sort(key=lambda j: j.get("queued_at") or "")
    return jobs


# Fields that are safe to show in a chat. The prompt and the follow-up text are left out.
BRIEF_FIELDS = ("id", "kind", "state", "queued_at", "finished_at", "draft_path", "error", "stage2_error")


def brief_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: job.get(key) for key in BRIEF_FIELDS}


def queue_position(profile: str, job_id: str) -> int:
    queued = [j for j in list_jobs(profile) if j.get("state") in {"queued", "running"}]
    for index, job in enumerate(queued, start=1):
        if job["id"] == job_id:
            return index
    return 0


def split_telegram(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    if not text:
        return [""]
    return [text[i : i + limit] for i in range(0, len(text), limit)]


def pending_jobs() -> list[dict[str, Any]]:
    root = overflow_root()
    jobs: list[dict[str, Any]] = []
    for folder in root.iterdir():
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        jobs_dir = folder / "jobs"
        if not jobs_dir.is_dir():
            continue
        for path in jobs_dir.glob("*.json"):
            job = json.loads(path.read_text(encoding="utf-8"))
            if job.get("state") == "queued":
                jobs.append(job)
    jobs.sort(key=lambda j: j.get("queued_at") or "")
    return jobs


def save_result(job: dict[str, Any], text: str) -> Path:
    path = profile_overflow_dir(job["profile"]) / "results" / f"{job['id']}.txt"
    path.write_text(text, encoding="utf-8")
    return path


def purge_old(now: datetime | None = None) -> int:
    """Delete old job JSON and overflow result files only under overflow_root().

    Never deletes anything under a profile workspace (writing, research, docs).
    """
    now = now or datetime.now(timezone.utc)
    removed = 0
    root = overflow_root().resolve()
    if not root.is_dir():
        return 0
    for folder in root.iterdir():
        jobs_dir = folder / "jobs"
        if not jobs_dir.is_dir():
            continue
        for path in jobs_dir.glob("*.json"):
            job = json.loads(path.read_text(encoding="utf-8"))
            delivered = job.get("delivered_at")
            if not delivered:
                continue
            try:
                when = datetime.fromisoformat(delivered)
            except ValueError:
                continue
            if now - when < PURGE_AFTER:
                continue
            path.unlink(missing_ok=True)
            result = Path(job["result_path"]) if job.get("result_path") else None
            if result and result.is_file():
                try:
                    result.resolve().relative_to(root)
                except ValueError:
                    result = None
                if result is not None:
                    result.unlink(missing_ok=True)
            removed += 1
    return removed


def _as_person(job: dict[str, Any], fn: Callable[..., Any], *args: Any) -> Any:
    """Run one job's step as the person who asked for it, so 'today' uses their own zone."""
    slug = str(job.get("profile") or "")
    if not slug:
        return fn(*args)
    with use_person(slug):
        return fn(*args)


def run_worker(
    runner: Callable[[dict[str, Any]], str],
    deliver: Callable[[dict[str, Any], str], None] | None = None,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
) -> int:
    lock = ExclusiveFileLock(lock_path())
    try:
        lock.acquire(blocking=False)
    except LockBusy:
        return 0
    processed = 0
    try:
        while True:
            jobs = pending_jobs()
            if not jobs:
                break
            job = jobs[0]
            job["state"] = "running"
            job["started_at"] = datetime.now(timezone.utc).isoformat()
            write_job(job)
            started = time.monotonic()
            try:
                text = _as_person(job, runner, job)
                if time.monotonic() - started > timeout_sec:
                    raise TimeoutError("overflow hard timeout")
                prior_result = job.get("result_path")
                result = save_result(job, text)
                job["result_path"] = prior_result or str(result)
                job["state"] = "done"
                job["finished_at"] = datetime.now(timezone.utc).isoformat()
                if deliver is not None:
                    _as_person(job, deliver, job, text)
                    job["delivered_at"] = datetime.now(timezone.utc).isoformat()
                write_job(job)
            except TimeoutError as exc:
                job["state"] = "timeout"
                job["error"] = str(exc)
                job["finished_at"] = datetime.now(timezone.utc).isoformat()
                write_job(job)
            except Exception as exc:  # noqa: BLE001 - worker must keep going
                job["state"] = "failed"
                job["error"] = str(exc)
                job["finished_at"] = datetime.now(timezone.utc).isoformat()
                write_job(job)
            processed += 1
        purge_old()
    finally:
        lock.release()
    return processed
