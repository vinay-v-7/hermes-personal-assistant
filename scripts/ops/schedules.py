"""Create the scheduled Hermes jobs for each person, if they are missing.

Times come from assistant.toml: a person may set schedule = { digest-prepare = "06:00", ... }.
Otherwise the defaults below are used. The second person's prepare and topics jobs
start a few minutes later, so the two people's runs do not overlap.
Usage: python scripts/ops/schedules.py [--dry-run]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


@dataclass(frozen=True)
class Job:
    name: str
    script: str
    time: str           # default HH:MM, clock time in the person's zone
    dom: str = "*"      # cron day-of-month
    month: str = "*"    # cron month
    dow: str = "*"      # cron day-of-week (0 = Sunday)
    second_offset: int = 0  # minutes added for the second person


JOBS = [
    Job("digest-prepare", "cron_digest_prepare.py", "06:00", second_offset=8),
    Job("digest-send", "cron_digest_send.py", "06:30"),
    Job("brief-full", "cron_brief_full.py", "11:00"),
    Job("brief-evening", "cron_brief_evening.py", "19:00"),
    Job("cleanup-weekly", "cron_cleanup.py", "10:00", dow="0"),
    Job("topics-weekly", "cron_topics_weekly.py", "10:00", dow="1", second_offset=5),
    Job("digest-reset-seen", "cron_digest_reset.py", "03:00", dom="1", month="*/2"),
]


def add_minutes(hhmm: str, minutes: int) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    total = (h * 60 + m + minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def time_for(row: dict, index: int, job: Job) -> str:
    custom = (row.get("schedule") or {}).get(job.name)
    if custom is not None:
        if not C.HHMM.match(str(custom)):
            raise ValueError(f"schedule.{job.name} must be HH:MM")
        return str(custom)
    return add_minutes(job.time, job.second_offset) if index == 1 else job.time


def cron_expression(hhmm: str, job: Job) -> str:
    h, m = hhmm.split(":")
    return f"{int(m)} {int(h)} {job.dom} {job.month} {job.dow}"


def create_argv(slug: str, job: Job, hhmm: str, hermes: str) -> list[str]:
    return [
        hermes, "-p", slug, "cron", "create", cron_expression(hhmm, job),
        "--name", job.name,
        "--no-agent",
        "--script", job.script,
        "--deliver", "local",
        "--workdir", str(C.profile_dir(slug) / "scripts"),
        "--interpreter", str(C.venv_python()),
    ]


def has_job(listing: str, name: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", listing) is not None


def main(argv: list[str] | None = None, runner=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    kwargs = {} if runner is None else {"runner": runner}
    hermes = C.hermes_bin()
    status = 0
    for index, row in enumerate(C.people()):
        slug = row["slug"]
        if not C.check_home_exists(slug):
            status = 1
            continue
        code, listing = C.query([hermes, "-p", slug, "cron", "list"], **kwargs)
        if code:
            print(f"{slug}: could not read the current jobs (exit {code}). Nothing was created for this person.")
            status = 1
            continue
        for job in JOBS:
            if has_job(listing, job.name):
                print(f"{slug}: {job.name} already set")
                continue
            try:
                hhmm = time_for(row, index, job)
            except ValueError as exc:
                print(f"{slug}: {exc}")
                status = 1
                continue
            code = C.run(create_argv(slug, job, hhmm, hermes), dry_run=args.dry_run, **({"runner": kwargs["runner"]} if kwargs else {}))
            if args.dry_run:
                print(f"{slug}: {job.name} would be created at {hhmm}")
            elif code == 0:
                print(f"{slug}: {job.name} created at {hhmm}")
            else:
                status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
