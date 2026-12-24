#!/usr/bin/env python3
"""6:30 reading digest. Scrape lane is queued only from this script."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable
from urllib.error import URLError
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from lib.clock import (
    MONTHS,
    WEEKDAYS,
    WEEKDAYS_FULL,
    day_of,
    describe_day,
    describe_value,
    now_local,
)
from lib.envfile import load_dotenv
from lib.gcal import describe_event, list_events
from lib.jsonutil import parse_payload as parse_payload
from lib.mail import TaskStore
from lib.overflow_core import (
    DELIVER_HOLD,
    LANE_SCRAPE,
    OverflowError,
    new_job,
    read_job,
)
from lib.profile import resolve_profile_dir, resolve_profile_name, workspace_dir
from lib import settings
from lib.store import atomic_write_json, locked
from lib.tgformat import header, item
from lib.tgsend import telegram_send
from overflow import spawn_worker

DEFAULT_SECTIONS = ("articles", "news", "videos")
EXTRA_CAPS = {"jobs": 5, "fellowships": 5, "events": 5}
CAPS = {"articles": 2, "news": 3, "videos": 2, "instagram": 2}
SETUP_NOTE = "Other sections are not set up. Run python setup_assistant.py --section overflow."
MAX_AGE_DAYS = {
    "news": 7,
    "articles": 14,
    "videos": 730,
    "instagram": 14,
    "jobs": 30,
    "fellowships": 30,
}
# Collector jobs run one at a time across both profiles, so send waits longer
# and delivers whatever groups finished.
WAIT_SEC = 15 * 60
# Shared sections show only items the collector rated 6+ (then backup fill).
MIN_SCORE = 6
# Short explainers only: 1 to 5 minutes.
MAX_VIDEO_SEC = 5 * 60
MIN_VIDEO_SEC = 60
PROBE_LIMIT = 10
PROBE_TIMEOUT_SEC = 45
VIDEO_SEARCH_TIMEOUT_SEC = 60
RSS_TIMEOUT_SEC = 20
VIDEO_CONCEPTS_PER_DAY = 3
# One focused collector job per group. Openings means the jobs and fellowships sections.
GROUPS: dict[str, tuple[str, ...]] = {
    "reading": ("articles", "news"),
    "videos": ("videos",),
    "instagram": ("instagram",),
    "openings": ("jobs", "fellowships"),
    "events": ("events",),
}
TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "igsh",
    "igshid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "si",
    "feature",
}
YOUTUBE_HOSTS = {"youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
INSTAGRAM_HOSTS = {"instagram.com", "m.instagram.com"}
SURPLUS = {
    "articles": 8,
    "news": 10,
    "videos": 8,
    "instagram": 8,
    "jobs": 15,
    "fellowships": 15,
    "events": 12,
}
Runner = Callable[[list[str]], str]
Opener = Callable[[str], str]
DIGEST_KEYS = (
    "articles",
    "news",
    "videos",
    "instagram",
    "jobs",
    "fellowships",
    "events",
)
SHARED_KEYS = ("articles", "news", "videos", "instagram")


def die(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    raise SystemExit(code)


def digest_dir(profile_dir: Path) -> Path:
    path = workspace_dir(profile_dir) / "digest"
    path.mkdir(parents=True, exist_ok=True)
    return path


def topics_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "topics.md"


def seen_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "seen.json"


def events_shown_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "events-shown.json"


def brief_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "brief.json"


def target_weekend(today: date) -> tuple[date, date]:
    """Coming weekend Mon–Fri; next weekend on Sat/Sun."""
    weekday = today.weekday()
    if weekday <= 4:
        sat = today + timedelta(days=5 - weekday)
    elif weekday == 5:
        sat = today + timedelta(days=7)
    else:
        sat = today + timedelta(days=6)
    return sat, sat + timedelta(days=1)


def weekend_heading(sat: date, sun: date) -> str:
    return (
        f"Weekend networking, {WEEKDAYS[sat.weekday()]} {sat.day} to "
        f"{WEEKDAYS[sun.weekday()]} {sun.day} {MONTHS[sun.month - 1]}"
    )


def load_events_shown(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, str] = {}
    for url, event_date in data.items():
        key = normalise_url(str(url))
        day = str(event_date or "")[:10]
        if key and day:
            out[key] = day
    return out


def record_events_shown(
    path: Path,
    events: list[dict[str, Any]],
    *,
    today: date | None = None,
) -> dict[str, str]:
    today = today or now_local().date()
    lock = path.with_name(path.name + ".lock")
    with locked(lock):
        shown = load_events_shown(path)
        for row in events:
            url = normalise_url(str(row.get("url") or ""))
            day = str(row.get("date") or "")[:10]
            if url and day:
                shown[url] = day
        shown = {
            url: day
            for url, day in shown.items()
            if day >= today.isoformat()
        }
        atomic_write_json(path, shown)
        return shown


def pending_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "pending.json"


def candidates_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "candidates.json"


def load_candidates(path: Path) -> dict[str, list[dict[str, Any]]]:
    if not path.is_file():
        return {"news": [], "videos": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"news": [], "videos": []}
    if not isinstance(data, dict):
        return {"news": [], "videos": []}
    news = data.get("news") if isinstance(data.get("news"), list) else []
    videos = data.get("videos") if isinstance(data.get("videos"), list) else []
    return {
        "news": [row for row in news if isinstance(row, dict)],
        "videos": [row for row in videos if isinstance(row, dict)],
    }


def save_candidates(path: Path, news: list[dict[str, Any]], videos: list[dict[str, Any]]) -> None:
    atomic_write_json(path, {"news": news, "videos": videos})


def _fallback_topic_phrases(text: str) -> list[str]:
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split(",") if part.strip()]
        if parts:
            return parts
    return []


def topic_phrases(text: str) -> dict[str, list[str]]:
    """Parse ## News searches and ## Video concepts bullet lists.

    Missing sections fall back to splitting the first topics line on commas.
    """
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            current = heading.group(1).strip().lower()
            sections.setdefault(current, [])
            continue
        if current is None:
            continue
        bullet = re.match(r"^\s*[-*]\s+(.+)$", line)
        if bullet:
            phrase = bullet.group(1).strip()
            if phrase:
                sections[current].append(phrase)
    news = list(sections.get("news searches") or [])
    videos = list(sections.get("video concepts") or [])
    fallback = _fallback_topic_phrases(text)
    if not news:
        news = list(fallback)
    if not videos:
        videos = list(fallback)
    return {"news": news, "videos": videos}


def phrases_for_day(phrases: list[str], today: date, count: int = VIDEO_CONCEPTS_PER_DAY) -> list[str]:
    if not phrases:
        return []
    start = today.toordinal() % len(phrases)
    out: list[str] = []
    for index in range(min(count, len(phrases))):
        out.append(phrases[(start + index) % len(phrases)])
    return out


def search_query(phrase: str) -> str:
    phrase = (phrase or "").strip()
    if not phrase:
        return ""
    if phrase.lower().endswith("explained"):
        return phrase
    return f"{phrase} explained"


def topic_overlap(title: str, phrases: list[str]) -> int:
    words = set(re.findall(r"[a-z0-9]+", (title or "").lower()))
    score = 0
    for phrase in phrases:
        for word in re.findall(r"[a-z0-9]+", phrase.lower()):
            if len(word) >= 3 and word in words:
                score += 1
    return score


def near_dup_title(left: str, right: str) -> bool:
    a = re.sub(r"[^a-z0-9]+", " ", (left or "").lower()).strip()
    b = re.sub(r"[^a-z0-9]+", " ", (right or "").lower()).strip()
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 24 and len(b) >= 24 and (a in b or b in a):
        return True
    return False


def run_ytdlp(argv: list[str], timeout_sec: int = VIDEO_SEARCH_TIMEOUT_SEC) -> str:
    exe = shutil.which("yt-dlp")
    if not exe:
        return ""
    cmd = [exe, *argv[1:]] if argv and argv[0] in {"yt-dlp", exe} else [exe, *argv]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout or ""


def urlopen_text(url: str, timeout_sec: int = RSS_TIMEOUT_SEC) -> str:
    request = Request(url, headers={"User-Agent": "PersonalAssistantDigest/1.0"})
    with urlopen(request, timeout=timeout_sec) as response:
        return response.read().decode("utf-8", errors="replace")


def search_videos(
    phrases: list[str],
    *,
    seen: set[str] | None = None,
    today: date | None = None,
    runner: Runner | None = None,
    probe: Probe | None = None,
) -> list[dict[str, Any]]:
    """Script-driven YouTube search. Duration 60 to 300 s; drop older than 730 days."""
    today = today or now_local().date()
    seen = seen or set()
    runner = runner or run_ytdlp
    probe = probe if probe is not None else probe_media
    found: list[dict[str, Any]] = []
    used: set[str] = set()
    for phrase in phrases:
        query = search_query(phrase)
        if not query:
            continue
        argv = [
            "yt-dlp",
            "-j",
            "--flat-playlist",
            "--no-warnings",
            "--playlist-end",
            "15",
            f"ytsearch15:{query}",
        ]
        stdout = runner(argv)
        for line in (stdout or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            vid = str(data.get("id") or "").strip()
            if not vid:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            key = normalise_url(url)
            if not key or key in seen or key in used:
                continue
            seconds = as_seconds(data.get("duration"))
            if seconds is not None and (seconds < MIN_VIDEO_SEC or seconds > MAX_VIDEO_SEC):
                continue
            views = data.get("view_count")
            try:
                view_count = int(views) if views is not None else 0
            except (TypeError, ValueError):
                view_count = 0
            row: dict[str, Any] = {
                "title": str(data.get("title") or vid).strip(),
                "url": url,
                "channel": str(data.get("channel") or data.get("uploader") or "").strip(),
                "view_count": view_count,
                "score": 0,
            }
            if seconds is not None:
                row["duration_sec"] = seconds
            used.add(key)
            found.append(row)
    found.sort(key=lambda row: (-int(row.get("view_count") or 0), str(row.get("title") or "")))
    pool = found[:PROBE_LIMIT]
    if probe is not None and pool:
        with ThreadPoolExecutor(max_workers=4) as pool_exec:
            facts = list(pool_exec.map(lambda row: probe(str(row["url"])), pool))
    else:
        facts = [None] * len(pool)
    kept: list[dict[str, Any]] = []
    for row, fact in zip(pool, facts):
        row = dict(row)
        if fact:
            if fact.get("published"):
                row["published"] = fact["published"]
            if fact.get("duration_sec"):
                row["duration_sec"] = fact["duration_sec"]
        seconds = as_seconds(row.get("duration_sec"))
        if seconds is None or seconds < MIN_VIDEO_SEC or seconds > MAX_VIDEO_SEC:
            continue
        row["duration_sec"] = seconds
        published = item_day(row.get("published"))
        if published is None:
            continue
        if (today - published).days > MAX_AGE_DAYS["videos"]:
            continue
        row["published"] = published.isoformat()
        kept.append(row)
    return kept


def fetch_news_rss(
    phrases: list[str],
    *,
    opener: Opener | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Google News RSS per phrase. No API key."""
    today = today or now_local().date()
    opener = opener or urlopen_text
    found: list[dict[str, Any]] = []
    used: set[str] = set()
    for phrase in phrases:
        phrase = (phrase or "").strip()
        if not phrase:
            continue
        query = quote_plus(f"{phrase} when:3d")
        feed_url = (
            f"https://news.google.com/rss/search?q={query}&{news_edition()}"
        )
        try:
            xml_text = opener(feed_url)
        except (OSError, URLError, TimeoutError, ValueError):
            continue
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            continue
        for entry in root.findall("./channel/item"):
            title = (entry.findtext("title") or "").strip()
            link = (entry.findtext("link") or "").strip()
            if not title or not link:
                continue
            key = normalise_url(link)
            if not key or key in used:
                continue
            source = ""
            source_el = entry.find("source")
            if source_el is not None and (source_el.text or "").strip():
                source = source_el.text.strip()
            elif " - " in title:
                title, _, source = title.rpartition(" - ")
                title = title.strip()
                source = source.strip()
            published = None
            raw_pub = (entry.findtext("pubDate") or "").strip()
            if raw_pub:
                try:
                    published = parsedate_to_datetime(raw_pub)
                    if published.tzinfo is None:
                        published = published.replace(tzinfo=timezone.utc)
                    published = published.astimezone(timezone.utc).date()
                except (TypeError, ValueError, IndexError, OverflowError):
                    published = None
            if published is None:
                continue
            if (today - published).days > MAX_AGE_DAYS["news"]:
                continue
            used.add(key)
            found.append(
                {
                    "title": title,
                    "url": link,
                    "source": source,
                    "published": published.isoformat(),
                    "score": 0,
                }
            )
    return found


def apply_video_ranking(
    candidates: list[dict[str, Any]],
    ranked: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    score_map = {normalise_url(str(row.get("url") or "")): row for row in ranked}
    out: list[dict[str, Any]] = []
    for cand in candidates:
        row = dict(cand)
        hit = score_map.get(normalise_url(str(row.get("url") or "")))
        if hit:
            row["score"] = item_score(hit)
            if hit.get("summary"):
                row["summary"] = hit["summary"]
            if hit.get("title"):
                row["title"] = hit["title"]
        else:
            row.setdefault("score", 0)
        out.append(row)
    for row in ranked:
        key = normalise_url(str(row.get("url") or ""))
        if key and key not in {normalise_url(str(c.get("url") or "")) for c in out}:
            out.append(dict(row))
    return out


def fill_from_backup(
    selected: dict[str, Any],
    *,
    key: str,
    pool: list[dict[str, Any]],
    phrases: list[str],
    today: date,
    seen: set[str],
) -> None:
    """Top up selected[key] to CAPS from backup candidates (no score floor)."""
    cap = CAPS[key]
    have = list(selected.get(key) or [])
    used = {normalise_url(str(row.get("url") or "")) for row in have}
    used |= seen
    titles = [str(row.get("title") or "") for row in have]
    remaining: list[dict[str, Any]] = []
    for row in pool:
        url = normalise_url(str(row.get("url") or ""))
        if not url or url in used:
            continue
        published = item_day(row.get("published"))
        if published is None:
            continue
        if (today - published).days > MAX_AGE_DAYS[key]:
            continue
        if key == "videos":
            seconds = as_seconds(row.get("duration_sec"))
            if seconds is None or seconds < MIN_VIDEO_SEC or seconds > MAX_VIDEO_SEC:
                continue
        title = str(row.get("title") or "")
        if key == "news" and any(near_dup_title(title, other) for other in titles):
            continue
        remaining.append(dict(row))
    if key == "videos":
        remaining.sort(
            key=lambda row: (
                -topic_overlap(str(row.get("title") or ""), phrases),
                -int(row.get("view_count") or 0),
            )
        )
    else:
        remaining.sort(
            key=lambda row: (
                -topic_overlap(str(row.get("title") or ""), phrases),
                -(item_day(row.get("published")) or date.min).toordinal(),
            )
        )
    for row in remaining:
        if len(have) >= cap:
            break
        url = normalise_url(str(row.get("url") or ""))
        title = str(row.get("title") or "")
        have.append(row)
        used.add(url)
        titles.append(title)
    selected[key] = have


def load_seen(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        urls = data.get("urls") or []
    else:
        urls = data
    return {normalise_url(str(item)) for item in urls if item}


def save_seen(path: Path, urls: set[str]) -> None:
    atomic_write_json(path, {"urls": sorted(urls)})


def append_seen(path: Path, urls: list[str]) -> set[str]:
    lock = path.with_name(path.name + ".lock")
    with locked(lock):
        seen = load_seen(path)
        for url in urls:
            seen.add(normalise_url(url))
        save_seen(path, seen)
        return seen


def reset_seen(path: Path) -> None:
    save_seen(path, set())


def youtube_id(url: str) -> str | None:
    parts = urlsplit((url or "").strip())
    host = parts.netloc.lower().removeprefix("www.")
    if host not in YOUTUBE_HOSTS:
        return None
    if host == "youtu.be":
        vid = parts.path.strip("/").split("/")[0]
        return vid or None
    if parts.path.rstrip("/") == "/watch":
        vid = dict(parse_qsl(parts.query)).get("v")
        return vid or None
    bits = parts.path.strip("/").split("/")
    if len(bits) >= 2 and bits[0] in {"shorts", "live", "embed", "v"}:
        return bits[1] or None
    return None


def instagram_code(url: str) -> str | None:
    parts = urlsplit((url or "").strip())
    host = parts.netloc.lower().removeprefix("www.")
    if host not in INSTAGRAM_HOSTS:
        return None
    bits = parts.path.strip("/").split("/")
    # /reel/CODE, /p/CODE, or /<user>/reel/CODE
    for index, bit in enumerate(bits[:-1]):
        if bit in {"reel", "reels", "p", "tv"}:
            return bits[index + 1] or None
    return None


def normalise_url(url: str) -> str:
    """Stable key for the seen log.

    Keeps the query string (minus tracking params) so links that differ only
    by query, such as every YouTube watch?v= link, stay distinct.
    """
    raw = (url or "").strip()
    vid = youtube_id(raw)
    if vid:
        return f"https://youtube.com/watch?v={vid}"
    code = instagram_code(raw)
    if code:
        return f"https://instagram.com/reel/{code}"
    parts = urlsplit(raw)
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.rstrip("/") or "/"
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMS and not key.lower().startswith("utm_")
    )
    return urlunsplit((parts.scheme.lower() or "https", host, path, urlencode(query), ""))


def items_of(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = payload.get(key) or []
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for item in rows:
        if isinstance(item, str):
            out.append({"title": item, "url": item})
            continue
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or item.get("link") or "").strip()
        title = str(item.get("title") or item.get("name") or url).strip()
        if not url:
            continue
        row = dict(item)
        row["url"] = url
        row["title"] = title
        out.append(row)
    return out


def drop_seen(items: list[dict[str, Any]], seen: set[str]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    used: set[str] = set()
    for item in items:
        url = normalise_url(str(item.get("url") or ""))
        if not url or url in seen or url in used:
            continue
        used.add(url)
        kept.append(item)
    return kept


def item_day(value: Any) -> date | None:
    day = day_of(value)
    if not day:
        return None
    try:
        return date.fromisoformat(day)
    except ValueError:
        return None


def item_score(row: dict[str, Any]) -> int:
    try:
        return int(row.get("score") or 0)
    except (TypeError, ValueError):
        return 0


def fresh_rank(
    items: list[dict[str, Any]],
    key: str,
    today: date,
) -> list[dict[str, Any]]:
    max_age = MAX_AGE_DAYS[key]
    require_date = key in SHARED_KEYS
    kept: list[dict[str, Any]] = []
    for item in items:
        row = dict(item)
        published = item_day(row.get("published"))
        deadline = item_day(row.get("deadline"))
        if deadline is not None and deadline < today:
            continue
        if published is None:
            if require_date:
                continue
            row["undated"] = True
            kept.append(row)
            continue
        if (today - published).days > max_age:
            continue
        row["published"] = published.isoformat()
        if deadline is not None:
            row["deadline"] = deadline.isoformat()
        kept.append(row)

    def sort_key(row: dict[str, Any]) -> tuple[bool, int, int]:
        published = item_day(row.get("published"))
        undated = bool(row.get("undated"))
        pub_ord = published.toordinal() if published and not undated else -1
        # Dated rows first, then score desc, then published desc.
        return (undated, -item_score(row), -pub_ord)

    kept.sort(key=sort_key)
    return kept


Probe = Callable[[str], "dict[str, Any] | None"]


def probe_media(url: str, timeout_sec: int = PROBE_TIMEOUT_SEC) -> dict[str, Any] | None:
    """Read real duration and upload date with yt-dlp. None if it can't tell."""
    exe = shutil.which("yt-dlp")
    if not exe:
        return None
    argv = [exe, "-j", "--skip-download", "--no-warnings", "--no-playlist", url]
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in (result.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        out: dict[str, Any] = {}
        duration = data.get("duration")
        if isinstance(duration, (int, float)) and duration > 0:
            out["duration_sec"] = int(duration)
        raw_day = str(data.get("upload_date") or "")
        if re.fullmatch(r"\d{8}", raw_day):
            out["published"] = f"{raw_day[:4]}-{raw_day[4:6]}-{raw_day[6:]}"
        return out
    return None


def as_seconds(value: Any) -> int | None:
    try:
        seconds = int(float(value))
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def screen_media(
    items: list[dict[str, Any]],
    key: str,
    probe: Probe | None,
) -> list[dict[str, Any]]:
    """Videos: YouTube only, confirmed under 5 minutes. Instagram: reel/post links.

    The probe's date and duration win over the collector's. If the probe can't
    read a link, the collector's own duration_sec is used; a video with no known
    duration is dropped.
    """
    if key == "videos":
        pool = [row for row in items if youtube_id(str(row.get("url") or ""))]
    else:
        pool = [row for row in items if instagram_code(str(row.get("url") or ""))]
    pool.sort(key=lambda row: -item_score(row))
    pool = pool[:PROBE_LIMIT]
    if probe is not None and pool:
        with ThreadPoolExecutor(max_workers=4) as pool_exec:
            facts = list(pool_exec.map(lambda row: probe(str(row["url"])), pool))
    else:
        facts = [None] * len(pool)
    kept: list[dict[str, Any]] = []
    for row, fact in zip(pool, facts):
        row = dict(row)
        if fact:
            if fact.get("published"):
                row["published"] = fact["published"]
            if fact.get("duration_sec"):
                row["duration_sec"] = fact["duration_sec"]
        seconds = as_seconds(row.get("duration_sec"))
        if seconds is None:
            if key == "videos":
                continue
        elif seconds > MAX_VIDEO_SEC:
            continue
        else:
            row["duration_sec"] = seconds
        kept.append(row)
    return kept


def greeting_for(profile: str) -> str:
    row = settings.person(profile)
    return str(row.get("greeting") or f"Good morning, {row['address']}.")


def sections_for(profile: str) -> tuple[str, ...]:
    """The digest sections this person picked in setup. Videos are on by default."""
    raw = settings.person(profile).get("digest_sections")
    return tuple(DEFAULT_SECTIONS if raw is None else raw)


def helper_on() -> bool:
    """News and events are collected by the Claude Code helper only when it is set up."""
    return (settings.load().get("overflow") or {}).get("helper", "none") == "claude"


def general_settings() -> dict[str, Any]:
    return settings.load().get("general") or {}


def home_city() -> str:
    return str(general_settings().get("city") or "").strip()


def general_currency() -> str:
    return str(general_settings().get("currency") or "USD")


def news_edition() -> str:
    general = general_settings()
    lang = str(general.get("language") or "en")
    country = str(general.get("country") or "US")
    return f"hl={lang}-{country}&gl={country}&ceid={country}:{lang}"


def event_settings(profile: str) -> dict[str, Any]:
    row = settings.person(profile).get("events") or {}
    return {
        "audience": str(row.get("audience") or "").strip(),
        "max_price": int(row.get("max_price") or 0),
    }


def event_max_price(profile: str) -> int:
    return event_settings(profile)["max_price"]


def is_home_city(row: dict[str, Any]) -> bool:
    """True when the event's city or venue names the home city. No city set means no offline events."""
    home = home_city().lower()
    if not home:
        return False
    place = f"{row.get('city') or ''} {row.get('venue') or ''}".lower()
    return home in place


def select_events(
    rows: list[dict[str, Any]],
    weekend: tuple[date, date],
    shown: set[str] | dict[str, str],
    *,
    max_price: int = 0,
) -> list[dict[str, Any]]:
    sat, sun = weekend
    allowed = {sat.isoformat(), sun.isoformat()}
    shown_urls = set(shown) if not isinstance(shown, set) else shown
    kept: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for row in rows:
        url = normalise_url(str(row.get("url") or ""))
        if not url or url in seen_urls:
            continue
        event_date = str(row.get("date") or "")[:10]
        if event_date not in allowed:
            continue
        mode = str(row.get("mode") or "").strip().lower()
        if mode == "offline" and not is_home_city(row):
            continue
        if mode not in {"online", "offline"}:
            continue
        price = row.get("price")
        if isinstance(price, bool) or not isinstance(price, (int, float)):
            continue
        if price < 0 or price > max_price:
            continue
        if item_score(row) < MIN_SCORE:
            continue
        seen_urls.add(url)
        out = dict(row)
        out["url"] = url
        out["new"] = url not in shown_urls
        kept.append(out)

    def sort_key(row: dict[str, Any]) -> tuple[Any, ...]:
        mode = str(row.get("mode") or "").lower()
        offline_first = 0 if mode == "offline" else 1
        return (
            -item_score(row),
            offline_first,
            str(row.get("date") or ""),
            str(row.get("start_time") or ""),
        )

    kept.sort(key=sort_key)
    return kept[: EXTRA_CAPS["events"]]


def select_items(
    payload: dict[str, Any],
    *,
    profile: str,
    seen: set[str],
    today: date | None = None,
    probe: Probe | None = None,
    weekend: tuple[date, date] | None = None,
    events_shown: set[str] | dict[str, str] | None = None,
) -> dict[str, Any]:
    today = today or now_local().date()
    selected: dict[str, Any] = {
        "articles": [],
        "news": [],
        "videos": [],
        "instagram": [],
        "jobs": [],
        "fellowships": [],
        "events": [],
        "instagram_status": str(payload.get("instagram_status") or "ok"),
    }
    wanted = set(sections_for(profile))
    for key in SHARED_KEYS:
        if key not in wanted:
            continue
        rows = drop_seen(items_of(payload, key), seen)
        if key in {"videos", "instagram"}:
            rows = screen_media(rows, key, probe)
        ranked = fresh_rank(rows, key, today)
        ranked = [row for row in ranked if item_score(row) >= MIN_SCORE]
        selected[key] = ranked[: CAPS[key]]
    for key, cap in EXTRA_CAPS.items():
        if key == "events" or key not in wanted:
            continue
        ranked = fresh_rank(drop_seen(items_of(payload, key), seen), key, today)
        selected[key] = ranked[:cap]
    if "events" in wanted:
        weekend = weekend or target_weekend(today)
        selected["events"] = select_events(
            items_of(payload, "events"),
            weekend,
            events_shown or set(),
            max_price=event_max_price(profile),
        )
    return selected


def format_items(title: str, items: list[dict[str, Any]], empty: str | None = None) -> list[str]:
    if not items:
        return [header(title), item(empty or "none")]
    lines = [header(title)]
    for row in items:
        bit = row.get("title") or row.get("url")
        url = row.get("url")
        details: list[str] = []
        if url and url != bit:
            details.append(str(url))
        seconds = as_seconds(row.get("duration_sec"))
        if seconds:
            minutes, secs = divmod(seconds, 60)
            details.append(f"{minutes}:{secs:02d} long" if minutes else f"{secs} sec long")
        if row.get("undated"):
            details.append("date not confirmed")
        else:
            published = row.get("published")
            if published:
                details.append(f"published {published}")
        deadline = row.get("deadline")
        if deadline:
            details.append(f"deadline {deadline}")
        lines.append(item(str(bit), details or None))
    return lines


def event_details(row: dict[str, Any]) -> list[str]:
    details: list[str] = []
    url = row.get("url")
    title = row.get("title")
    if url and url != title:
        details.append(str(url))
    when_bits: list[str] = []
    event_date = str(row.get("date") or "")[:10]
    if event_date:
        try:
            when_bits.append(describe_day(date.fromisoformat(event_date)))
        except ValueError:
            when_bits.append(event_date)
    start = str(row.get("start_time") or "").strip()
    if start:
        when_bits.append(start)
    if when_bits:
        details.append(" ".join(when_bits))
    mode = str(row.get("mode") or "").lower()
    if mode == "offline":
        venue = str(row.get("venue") or "").strip() or "venue TBD"
        details.append(", ".join(x for x in (str(row.get("city") or "").strip(), venue) if x))
    else:
        details.append("Online")
    fmt = str(row.get("format") or "").strip()
    audience = str(row.get("audience") or "").strip()
    if fmt or audience:
        label = fmt.capitalize() if fmt else "Event"
        details.append(f"{label}, {audience}" if audience else label)
    price = row.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool):
        details.append("Free" if price == 0 else f"{int(price)} {general_currency()}")
    if row.get("new"):
        details.append("new")
    return details


def format_events(
    title: str,
    items: list[dict[str, Any]],
    empty: str | None = None,
) -> list[str]:
    if not items:
        return [header(title), item(empty or "No weekend events found today")]
    lines = [header(title)]
    for row in items:
        bit = row.get("title") or row.get("url")
        lines.append(item(str(bit), event_details(row) or None))
    return lines


def format_digest(
    *,
    profile: str,
    selected: dict[str, Any],
    day_summary: str,
    instagram_failed: bool,
    unavailable: set[str] | None = None,
    auth_note: str | None = None,
    weekend: tuple[date, date] | None = None,
) -> str:
    unavailable = unavailable or set()
    wanted = set(sections_for(profile))
    missing = "Couldn't fetch these today"

    def empty_for(key: str, default: str | None = None) -> str | None:
        return missing if key in unavailable else default

    blocks: list[list[str]] = []
    if "articles" in wanted:
        blocks.append(format_items("Articles", selected.get("articles") or [], empty_for("articles")))
    if "news" in wanted:
        blocks.append(format_items("News", selected.get("news") or [], empty_for("news")))
    if auth_note:
        blocks.append([auth_note])
    if "videos" in wanted:
        blocks.append(
            format_items(
                "Videos (under 5 min)",
                selected.get("videos") or [],
                empty_for("videos", "No short videos found today"),
            )
        )
    if "instagram" in wanted:
        failed = instagram_failed and "instagram" not in unavailable
        block = format_items(
            "Instagram",
            selected.get("instagram") or [],
            empty="Couldn't fetch Instagram videos today" if "instagram" in unavailable else "No new reels today",
        )
        if failed:
            block.append(item("Couldn't fetch Instagram videos today"))
        blocks.append(block)
    if "jobs" in wanted:
        blocks.append(format_items("Jobs", selected.get("jobs") or [], empty_for("jobs", "No new openings today")))
    if "fellowships" in wanted:
        blocks.append(
            format_items(
                "Fellowships, workshops and camps",
                selected.get("fellowships") or [],
                empty_for("fellowships", "No new openings today"),
            )
        )
    if "events" in wanted:
        sat, sun = weekend or target_weekend(now_local().date())
        blocks.append(
            format_events(
                weekend_heading(sat, sun),
                selected.get("events") or [],
                empty=empty_for("events", "No weekend events found today"),
            )
        )
    lines = [greeting_for(profile), "", day_summary.strip()]
    for block in blocks:
        lines.append("")
        lines.extend(block)
    return "\n".join(lines).strip() + "\n"


def groups_for(profile: str) -> list[str]:
    wanted = set(sections_for(profile))
    groups: list[str] = []
    if wanted & {"articles", "news"}:
        groups.append("reading")
    if "videos" in wanted:
        groups.append("videos")
    if "instagram" in wanted:
        groups.append("instagram")
    if wanted & {"jobs", "fellowships"}:
        groups.append("openings")
    if "events" in wanted:
        groups.append("events")
    return groups


QUALITY_RUBRIC = (
    "Quality bar. Only items you score 6 or higher are kept; a later step picks the "
    "best few per section. Score honestly against this person's topics:\n"
    "- 9 to 10: must-see. Specific, insightful, new, from a credible source.\n"
    "- 7 to 8: clearly worth their time. A real idea, story, case study, or data.\n"
    "- 5 to 6: relevant but ordinary.\n"
    "- below 5: skip it.\n"
    "Reject: SEO listicles, 'ultimate guide' or 'top N tools' roundups, course, webinar "
    "or event landing pages, vendor marketing, aggregator or digest pages, press-release "
    "rewrites, paywalled pages, and anything only loosely on topic.\n"
)

def events_rubric(profile: str) -> str:
    audience = event_settings(profile)["audience"] or "the reader"
    return (
        f"Quality bar. Score on networking value for {audience}. Only items you score 6 or higher "
        f"are kept; a later step picks up to {EXTRA_CAPS['events']}.\n"
        f"- 9 to 10: an in-person gathering for {audience}, with clear time to meet people, "
        "from a credible community or organiser.\n"
        "- 7 to 8: a related meetup these people attend, or an interactive online community session.\n"
        "- 5 to 6: relevant topic but limited interaction, such as a large conference track "
        "or a passive online panel.\n"
        "Reject: one-way webinars and livestreams, vendor demos and sales funnels, paid course "
        "previews, job fairs and hiring drives, events aimed at students only, and anything the "
        f"audience above would not attend.\n"
    )


def events_task(profile: str, weekend: tuple[date, date]) -> str:
    sat, sun = weekend
    ev = event_settings(profile)
    audience = ev["audience"] or "the reader"
    city = home_city()
    country = str(general_settings().get("country") or "").strip()
    dates_line = (
        f"{WEEKDAYS_FULL[sat.weekday()]} {sat.day} {MONTHS[sat.month - 1]} {sat.year} "
        f"and {WEEKDAYS_FULL[sun.weekday()]} {sun.day} {MONTHS[sun.month - 1]} {sun.year}"
    )
    online = (
        f"Online events: any location, but registration must be open to someone in {country}, "
        "and the format must be interactive, not a one-way broadcast.\n"
        if country
        else "Online events: any location, interactive formats only.\n"
    )
    offline = (
        f"Offline events: {city} only.\n" if city else "Offline events: none, because no city is set.\n"
    )
    where = f" in {city}" if city else ""
    return (
        f"Task: find {EXTRA_CAPS['events']} events taking place on {dates_line}.\n"
        f"Aim: Find events where {audience} can meet other people in the same field and grow "
        "their professional network.\n"
        "Wanted formats: meetups; networking mixers; panels with time for networking; roundtables "
        "and fireside chats with Q&A; unconferences; hands-on workshops with breakout groups.\n"
        f"{online}{offline}"
        f"Price: free or at most {ev['max_price']} {general_currency()} (or its equivalent). "
        "Drop the event if the price isn't stated.\n"
        "Method: run about 8 WebSearch queries mixing the audience's keywords, \"meetup\", "
        f"\"networking\" and \"online\" with the weekend dates{where}. Suggest these sources: "
        "Meetup, Luma, Eventbrite, LinkedIn events. Open each link with WebFetch to confirm the "
        "date, mode, venue, price, format, and that registration is open.\n"
        "Schema:\n"
        '{"events":[{"title":"","url":"","organiser":"","date":"YYYY-MM-DD",'
        '"start_time":"HH:MM","timezone":"","mode":"online|offline","venue":"",'
        '"city":"","price":0,'
        '"format":"meetup|mixer|panel|roundtable|workshop|conference|other",'
        '"audience":"who attends, in a few words","summary":"","score":1}]}\n'
    )


def seen_for_group(group: str, seen: set[str]) -> list[str]:
    if group == "videos":
        rows = [url for url in seen if youtube_id(url)]
    elif group == "instagram":
        rows = [url for url in seen if instagram_code(url)]
    else:
        rows = [url for url in seen if not youtube_id(url) and not instagram_code(url)]
    return sorted(rows)[:200]


def _format_video_candidates(candidates: list[dict[str, Any]]) -> str:
    if not candidates:
        return "(none)"
    lines: list[str] = []
    for row in candidates:
        title = str(row.get("title") or "").strip() or "(untitled)"
        channel = str(row.get("channel") or "").strip() or "unknown channel"
        seconds = as_seconds(row.get("duration_sec")) or 0
        minutes, secs = divmod(seconds, 60)
        length = f"{minutes}:{secs:02d}" if minutes else f"{secs}s"
        url = str(row.get("url") or "").strip()
        lines.append(f"- {title} | {channel} | {length} | {url}")
    return "\n".join(lines)


def group_task(
    group: str,
    *,
    news_phrases: list[str] | None = None,
    video_candidates: list[dict[str, Any]] | None = None,
    weekend: tuple[date, date] | None = None,
    profile: str = "",
) -> str:
    if group == "reading":
        phrase_line = ""
        if news_phrases:
            phrase_line = (
                "Also run searches for today's news phrases: "
                + "; ".join(news_phrases)
                + ".\n"
            )
        return (
            f"Task: find {SURPLUS['articles']} articles and {SURPLUS['news']} news items.\n"
            "- articles: long-form blog posts, essays, case studies, interviews or "
            "analysis published in the last 14 days.\n"
            "- news: reports of real, recent events published in the last 7 days.\n"
            f"{phrase_line}"
            "Method: run at least 8 WebSearch queries, each mixing a different topic "
            "phrase with the current month and year or 'this week'. Open promising "
            "results with WebFetch (or curl -s https://r.jina.ai/URL) to confirm the "
            "page loads and to read its published date. Keep going until you have the "
            "counts above or have tried 8 queries per section.\n"
            "Schema:\n"
            '{"articles":[{"title":"","url":"","source":"","summary":"","published":"YYYY-MM-DD","score":1}],'
            '"news":[{"title":"","url":"","source":"","summary":"","published":"YYYY-MM-DD","score":1}]}\n'
        )
    if group == "videos":
        return (
            f"Task: rank these YouTube video candidates. Return up to {SURPLUS['videos']} "
            "that teach a specific concept from the topics in under 5 minutes. "
            "Score how well each teaches a concrete concept. No tool use. Do not search "
            "the web or run shell commands. Only score URLs from the candidate list.\n"
            "Candidates (title | channel | length | url):\n"
            f"{_format_video_candidates(video_candidates or [])}\n"
            "Schema:\n"
            '{"videos":[{"url":"","score":1,"summary":""}]}\n'
        )
    if group == "instagram":
        return (
            f"Task: find {SURPLUS['instagram']} Instagram reels or posts published in "
            "the last 14 days.\n"
            "Instagram has no open search, so: run WebSearch queries such as "
            "site:instagram.com/reel <topic phrase> and site:instagram.com/p <topic "
            "phrase>, and look up creators, studios and institutions known for these "
            "topics. For each candidate link, confirm the date and creator with:\n"
            '  yt-dlp -j --skip-download --no-warnings "<instagram url>"\n'
            "(upload_date is YYYYMMDD, uploader is the account). Drop anything older "
            "than 14 days. Do not log in and do not use cookies.\n"
            'If nothing recent can be confirmed, return {"instagram":[],"instagram_status":"failed"}.\n'
            "Schema:\n"
            '{"instagram":[{"title":"","url":"","account":"","summary":"","published":"YYYY-MM-DD","score":1}],'
            '"instagram_status":"ok"}\n'
        )
    if group == "openings":
        return (
            f"Task: find {SURPLUS['jobs']} jobs and {SURPLUS['fellowships']} "
            "fellowships, workshops or camps, posted in the last 30 days.\n"
            "Set deadline when present. Open each link, confirm it loads, and confirm "
            "applications are still open. Drop anything closed or past deadline.\n"
            "Sources: LinkedIn Jobs, institute and firm career pages, professional "
            "bodies, and the sources named in the topics.\n"
            "Schema:\n"
            '{"jobs":[{"title":"","url":"","org":"","published":"YYYY-MM-DD","deadline":"YYYY-MM-DD","score":1}],'
            '"fellowships":[{"title":"","url":"","org":"","published":"YYYY-MM-DD","deadline":"YYYY-MM-DD","score":1}]}\n'
        )
    if group == "events":
        return events_task(profile, weekend or target_weekend(now_local().date()))
    raise ValueError(f"unknown digest group: {group}")


def build_group_prompt(
    group: str,
    topics: str,
    seen: set[str],
    today: date | None = None,
    *,
    news_phrases: list[str] | None = None,
    video_candidates: list[dict[str, Any]] | None = None,
    weekend: tuple[date, date] | None = None,
    profile: str = "",
) -> str:
    today = today or now_local().date()
    task = group_task(
        group,
        profile=profile,
        news_phrases=news_phrases,
        video_candidates=video_candidates,
        weekend=weekend,
    )
    if group == "events":
        return (
            "You are collecting one section of a morning digest for one person. "
            "Return STRICT JSON only, no markdown, no commentary.\n"
            f"Today is {today.isoformat()} ({now_local().tzname()}).\n\n"
            f"{task}\n"
            f"{events_rubric(profile)}\n"
            "Confirm each event's date, mode, venue, price and format from the page. "
            "Never invent a price or date. Drop events with no stated price. "
            "Rank by networking value for the reader.\n\n"
            f"Topics:\n{topics.strip()}\n"
        )
    seen_block = "\n".join(seen_for_group(group, seen)) or "(none)"
    date_note = (
        "No tool use for this job. Score only the listed candidates.\n\n"
        if group == "videos"
        else (
            "Read the date from the page or tool output. Never invent a date. Omit "
            "published if unknown; undated articles, news, videos and Instagram are "
            "dropped. Rank by score, then recency. Skip any URL in the seen list.\n\n"
        )
    )
    return (
        "You are collecting one section of a morning digest for one person. "
        "Return STRICT JSON only, no markdown, no commentary.\n"
        f"Today is {today.isoformat()} ({now_local().tzname()}).\n\n"
        f"{task}\n"
        f"{QUALITY_RUBRIC}\n"
        f"{date_note}"
        f"Topics:\n{topics.strip()}\n\n"
        f"Seen URLs:\n{seen_block}\n"
    )


def cmd_prepare(
    profile_dir: Path,
    *,
    runner: Runner | None = None,
    opener: Opener | None = None,
    probe: Probe | None = None,
) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    topics_file = topics_path(profile_dir)
    if not topics_file.is_file():
        die(f"missing topics file: {topics_file}")
    topics = topics_file.read_text(encoding="utf-8")
    seen = load_seen(seen_path(profile_dir))
    today = now_local().date()
    phrases = topic_phrases(topics)
    news_phrases = phrases["news"]
    video_phrases = phrases_for_day(phrases["videos"], today)
    video_candidates = search_videos(
        video_phrases,
        seen=seen,
        today=today,
        runner=runner,
        probe=probe,
    )
    news_candidates = fetch_news_rss(news_phrases, opener=opener, today=today)
    news_candidates = drop_seen(news_candidates, seen)
    save_candidates(candidates_path(profile_dir), news_candidates, video_candidates)
    jobs: dict[str, str] = {}
    queued_at = None
    weekend = target_weekend(today)
    for group in (groups_for(profile) if helper_on() else []):
        job = new_job(
            profile=profile,
            tool="claude",
            prompt=build_group_prompt(
                group,
                topics,
                seen,
                today=today,
                news_phrases=news_phrases if group == "reading" else None,
                video_candidates=video_candidates if group == "videos" else None,
                weekend=weekend if group == "events" else None,
                profile=profile,
            ),
            lane=LANE_SCRAPE,
            deliver_mode=DELIVER_HOLD,
        )
        jobs[group] = job["id"]
        queued_at = queued_at or job["queued_at"]
    atomic_write_json(pending_path(profile_dir), {"jobs": jobs, "queued_at": queued_at})
    if jobs:
        spawn_worker()
    return {
        "profile": profile,
        "jobs": jobs,
        "state": "queued",
        "candidates": {
            "news": len(news_candidates),
            "videos": len(video_candidates),
        },
    }


def load_pending(path: Path) -> dict[str, str]:
    """Group name to job id. An old single-job file maps to group "all"."""
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    jobs = data.get("jobs")
    if isinstance(jobs, dict):
        return {str(k): str(v) for k, v in jobs.items() if v}
    if data.get("id"):
        return {"all": str(data["id"])}
    return {}


def wait_for_job(profile: str, job_id: str, timeout_sec: int = WAIT_SEC) -> dict[str, Any]:
    deadline = time.time() + timeout_sec
    last: dict[str, Any] | None = None
    while time.time() < deadline:
        try:
            last = read_job(profile, job_id)
        except FileNotFoundError:
            last = None
        if last and last.get("state") in {"done", "failed", "timeout"}:
            return last
        time.sleep(2)
    return last or {"id": job_id, "state": "timeout", "error": "digest wait timed out"}


def wait_for_jobs(
    profile: str,
    jobs: dict[str, str],
    timeout_sec: int = WAIT_SEC,
) -> dict[str, dict[str, Any]]:
    """Wait for every group under one shared deadline."""
    deadline = time.time() + timeout_sec
    out: dict[str, dict[str, Any]] = {}
    for group, job_id in jobs.items():
        left = max(1, int(deadline - time.time()))
        job = wait_for_job(profile, job_id, timeout_sec=left)
        if job.get("state") not in {"done", "failed", "timeout"}:
            job = {**job, "state": "timeout", "error": "not ready by send time"}
        out[group] = job
    return out


def job_failure(job: dict[str, Any], text: str) -> str:
    if job.get("state") == "done":
        snippet = re.sub(r"\s+", " ", (text or "").strip())[:120]
        return f"collector returned no list: {snippet or 'empty result'}"
    return str(job.get("error") or job.get("state") or "unknown")


def load_job_text(job: dict[str, Any]) -> str:
    path = job.get("result_path")
    if path and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8")
    return ""


def day_summary_data(
    profile_dir: Path, when: datetime | None = None
) -> list[dict[str, Any]]:
    when = when or now_local()
    start = when.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    cal = list_events(
        profile_dir=profile_dir,
        mailbox="both",
        start=start.isoformat(timespec="seconds"),
        end=end.isoformat(timespec="seconds"),
    )
    blocks: list[dict[str, Any]] = []
    cal_items: list[dict[str, Any]] = []
    events = cal.get("events") or []
    if events:
        for event in events:
            mailbox = event.get("mailbox") or "calendar"
            title = event.get("summary") or "(no title)"
            when_s = event.get("when") or describe_event(event)
            flag = " [conflict]" if event.get("conflict") else ""
            cal_items.append(
                {
                    "text": str(title),
                    "meta": [f"{when_s}{flag}".strip(), str(mailbox)],
                }
            )
    else:
        cal_items.append({"text": "No calendar events", "meta": []})
    blocks.append({"title": f"Today, {describe_day(when)}", "items": cal_items})

    store = TaskStore(workspace_dir(profile_dir) / "tasks.json")
    day = when.strftime("%Y-%m-%d")
    reminders = [
        row
        for row in store.list()
        if row.get("done") is not True and day_of(row.get("at")) == day
    ]
    reminders.sort(key=lambda row: str(row.get("at") or ""))
    due = [
        row
        for row in store.list()
        if row.get("done") is not True and row.get("due") == day
    ]
    rem_items: list[dict[str, Any]] = []
    if reminders:
        for row in reminders:
            rem_items.append(
                {
                    "text": str(row.get("title") or "Reminder"),
                    "meta": [describe_value(row.get("at"))],
                }
            )
    else:
        rem_items.append({"text": "None", "meta": []})
    blocks.append({"title": "Reminders due today", "items": rem_items})

    task_items: list[dict[str, Any]] = []
    if due:
        for row in due:
            task_items.append({"text": str(row.get("title") or "Task"), "meta": []})
    else:
        task_items.append({"text": "None", "meta": []})
    blocks.append({"title": "Tasks due today", "items": task_items})
    return blocks


def day_summary(profile_dir: Path, when: datetime | None = None) -> str:
    blocks = day_summary_data(profile_dir, when=when)
    lines: list[str] = []
    for index, block in enumerate(blocks):
        if index:
            lines.append("")
        lines.append(header(str(block["title"])))
        for row in block.get("items") or []:
            meta = [m for m in (row.get("meta") or []) if m]
            lines.append(item(str(row.get("text") or ""), meta or None))
    return "\n".join(lines)


def _brief_item_meta(row: dict[str, Any], key: str) -> list[str]:
    if key == "events":
        return [bit for bit in event_details(row) if bit != row.get("url")]
    meta: list[str] = []
    source = row.get("source") or row.get("org") or row.get("account") or row.get("channel")
    if source:
        meta.append(str(source))
    seconds = as_seconds(row.get("duration_sec"))
    if seconds:
        minutes, secs = divmod(seconds, 60)
        meta.append(f"{minutes}:{secs:02d}" if minutes else f"{secs}s")
    if row.get("undated"):
        meta.append("date not confirmed")
    elif row.get("published"):
        meta.append(f"published {row['published']}")
    if row.get("deadline"):
        meta.append(f"deadline {row['deadline']}")
    return meta


def _brief_section(
    key: str,
    title: str,
    rows: list[dict[str, Any]],
    *,
    empty: str,
    unavailable: set[str],
) -> dict[str, Any]:
    if key in unavailable:
        empty_text = "Couldn't fetch these today"
    else:
        empty_text = empty
    items: list[dict[str, Any]] = []
    for row in rows:
        entry: dict[str, Any] = {
            "title": str(row.get("title") or row.get("url") or ""),
            "url": str(row.get("url") or ""),
            "source": str(
                row.get("source")
                or row.get("org")
                or row.get("account")
                or row.get("channel")
                or row.get("organiser")
                or ""
            ),
            "summary": str(row.get("summary") or ""),
            "meta": _brief_item_meta(row, key),
        }
        if row.get("new"):
            entry["new"] = True
        items.append(entry)
    return {
        "key": key,
        "title": title,
        "empty": empty_text,
        "items": items,
    }


def brief_payload(
    *,
    profile: str,
    selected: dict[str, Any] | None = None,
    summary_blocks: list[dict[str, Any]] | None = None,
    unavailable: set[str] | None = None,
    auth_note: str | None = None,
    weekend: tuple[date, date] | None = None,
    when: datetime | None = None,
) -> dict[str, Any]:
    when = when or now_local()
    selected = selected or {}
    unavailable = unavailable or set()
    weekend = weekend or target_weekend(when.date())
    sat, sun = weekend
    wanted = set(sections_for(profile))
    sections: list[dict[str, Any]] = [
        _brief_section(
            "articles",
            "Articles",
            selected.get("articles") or [],
            empty="none",
            unavailable=unavailable,
        ),
        _brief_section(
            "news",
            "News",
            selected.get("news") or [],
            empty="none",
            unavailable=unavailable,
        ),
        _brief_section(
            "videos",
            "Videos (under 5 min)",
            selected.get("videos") or [],
            empty="No short videos found today",
            unavailable=unavailable,
        ),
        _brief_section(
            "instagram",
            "Instagram",
            selected.get("instagram") or [],
            empty="No new reels today",
            unavailable=unavailable,
        ),
    ]
    if wanted & {"jobs", "fellowships"}:
        empty = "No new openings today"
        sections.append(
            _brief_section(
                "jobs",
                "Jobs",
                selected.get("jobs") or [],
                empty=empty,
                unavailable=unavailable,
            )
        )
        sections.append(
            _brief_section(
                "fellowships",
                "Fellowships, workshops and camps",
                selected.get("fellowships") or [],
                empty=empty,
                unavailable=unavailable,
            )
        )
    if "events" in wanted:
        sections.append(
            _brief_section(
                "events",
                weekend_heading(sat, sun),
                selected.get("events") or [],
                empty="No weekend events found today",
                unavailable=unavailable,
            )
        )
    sections = [section for section in sections if section["key"] in wanted]
    notes = [auth_note] if auth_note else []
    return {
        "date": when.date().isoformat(),
        "generated_at": when.isoformat(timespec="seconds"),
        "greeting": greeting_for(profile),
        "summary": summary_blocks or [],
        "notes": notes,
        "sections": sections,
    }


def write_brief(profile_dir: Path, payload: dict[str, Any]) -> Path:
    path = brief_path(profile_dir)
    atomic_write_json(path, payload)
    return path


def send_text(profile_dir: Path, text: str) -> None:
    env = load_dotenv(profile_dir / ".env")
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat = env.get("TELEGRAM_HOME_CHANNEL")
    if token and chat:
        telegram_send(token, chat, text, parse_mode="HTML")
        return
    out = digest_dir(profile_dir) / "last.txt"
    out.write_text(text, encoding="utf-8")


def history_path(profile_dir: Path) -> Path:
    return digest_dir(profile_dir) / "history.jsonl"


def append_digest_history(profile_dir: Path, selected: dict[str, Any], when: datetime | None = None) -> None:
    when = when or now_local()
    day = when.strftime("%Y-%m-%d")
    cutoff = (when - timedelta(days=30)).strftime("%Y-%m-%d")
    path = history_path(profile_dir)
    rows: list[dict[str, Any]] = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(row.get("date") or "")[:10] >= cutoff:
                rows.append(row)
    for key in ("articles", "news"):
        for article in selected.get(key) or []:
            title = str(article.get("title") or "").strip()
            url = str(article.get("url") or "").strip()
            if not title and not url:
                continue
            rows.append({"date": day, "title": title, "url": url, "kind": key})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def cmd_send(
    profile_dir: Path,
    wait_sec: int = WAIT_SEC,
    probe: Probe | None = probe_media,
) -> dict[str, Any]:
    profile = resolve_profile_name(profile_dir)
    when = now_local()
    summary_blocks = day_summary_data(profile_dir, when=when)
    summary = day_summary(profile_dir, when=when)
    jobs = load_pending(pending_path(profile_dir))
    instagram_failed = False
    used_urls: list[str] = []
    today = when.date()
    weekend = target_weekend(today)
    seen = load_seen(seen_path(profile_dir))
    events_shown = load_events_shown(events_shown_path(profile_dir))
    candidates = load_candidates(candidates_path(profile_dir))
    topics_file = topics_path(profile_dir)
    phrases = topic_phrases(topics_file.read_text(encoding="utf-8")) if topics_file.is_file() else {
        "news": [],
        "videos": [],
    }

    def persist_brief(
        selected: dict[str, Any] | None = None,
        *,
        unavailable: set[str] | None = None,
        auth_note: str | None = None,
    ) -> None:
        write_brief(
            profile_dir,
            brief_payload(
                profile=profile,
                selected=selected,
                summary_blocks=summary_blocks,
                unavailable=unavailable,
                auth_note=auth_note,
                weekend=weekend,
                when=when,
            ),
        )

    has_news = bool(candidates.get("news") or candidates.get("videos"))
    if not jobs and not has_news:
        text = summary + "\n\nReading list unavailable today\n"
        send_text(profile_dir, greeting_for(profile) + "\n\n" + text)
        persist_brief()
        return {"profile": profile, "ok": False, "reason": "no pending job"}
    finished = wait_for_jobs(profile, jobs, timeout_sec=wait_sec) if jobs else {}
    payload: dict[str, Any] = {}
    unavailable: set[str] = set()
    reasons: dict[str, str] = {}
    for group, job in finished.items():
        job_text = load_job_text(job) if job.get("state") == "done" else ""
        part = parse_payload(job_text) if job_text else None
        if not part:
            reasons[group] = job_failure(job, job_text)
            unavailable.update(GROUPS.get(group, DIGEST_KEYS))
            continue
        keys = GROUPS.get(group, (*DIGEST_KEYS, "instagram_status"))
        if "instagram" in keys:
            keys = (*keys, "instagram_status")
        payload.update({key: part[key] for key in keys if key in part})
    video_candidates = candidates.get("videos") or []
    if video_candidates:
        payload["videos"] = apply_video_ranking(
            video_candidates,
            items_of(payload, "videos"),
        )
        unavailable.discard("videos")
    news_candidates = candidates.get("news") or []
    if "news" in unavailable and news_candidates:
        unavailable.discard("news")
    if not payload and not video_candidates and not news_candidates:
        reason = "; ".join(dict.fromkeys(reasons.values())) or "unknown"
        text = (
            greeting_for(profile)
            + "\n\n"
            + summary
            + f"\n\nReading list unavailable today ({reason})\n"
        )
        send_text(profile_dir, text)
        persist_brief(unavailable=unavailable)
        return {"profile": profile, "ok": False, "reason": reason}
    selected = select_items(
        payload,
        profile=profile,
        seen=seen,
        today=today,
        probe=probe,
        weekend=weekend,
        events_shown=events_shown,
    )
    fill_from_backup(
        selected,
        key="news",
        pool=news_candidates,
        phrases=phrases.get("news") or [],
        today=today,
        seen=seen,
    )
    fill_from_backup(
        selected,
        key="videos",
        pool=video_candidates,
        phrases=phrases_for_day(phrases.get("videos") or [], today),
        today=today,
        seen=seen,
    )
    if selected.get("news"):
        unavailable.discard("news")
    if selected.get("videos"):
        unavailable.discard("videos")
    elif "videos" in reasons and not video_candidates:
        unavailable.add("videos")
    instagram_failed = str(selected.get("instagram_status") or "").lower() in {
        "failed",
        "error",
        "unavailable",
    }
    auth_note = None
    if any("authenticate" in (reason or "").lower() for reason in reasons.values()):
        auth_note = (
            "Collector sign-in expired; news and videos came from backup sources."
        )
        auth_note += "\nFix: run `claude` on the computer that runs the assistant and sign in again."
    text = format_digest(
        profile=profile,
        selected=selected,
        day_summary=summary,
        instagram_failed=instagram_failed,
        unavailable=unavailable,
        auth_note=auth_note,
        weekend=weekend,
    )
    if not jobs:
        text += "\n" + SETUP_NOTE + "\n"
    send_text(profile_dir, text)
    persist_brief(selected, unavailable=unavailable, auth_note=auth_note)
    for key in DIGEST_KEYS:
        if key == "events":
            continue
        for row in selected.get(key) or []:
            if row.get("url"):
                used_urls.append(str(row["url"]))
    append_seen(seen_path(profile_dir), used_urls)
    append_digest_history(profile_dir, selected)
    if "events" in sections_for(profile):
        record_events_shown(
            events_shown_path(profile_dir),
            selected.get("events") or [],
            today=today,
        )
    return {
        "profile": profile,
        "ok": True,
        "counts": {key: len(selected.get(key) or []) for key in DIGEST_KEYS},
        "instagram_failed": instagram_failed,
        "unavailable": sorted(unavailable),
        "reasons": reasons,
    }


def cmd_reset(profile_dir: Path) -> dict[str, Any]:
    reset_seen(seen_path(profile_dir))
    return {"profile": resolve_profile_name(profile_dir), "seen": 0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Daily reading digest.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare")
    sub.add_parser("send")
    sub.add_parser("reset-seen")
    args = parser.parse_args(argv)
    profile_dir = resolve_profile_dir(Path(__file__))
    try:
        if args.cmd == "prepare":
            payload = cmd_prepare(profile_dir)
        elif args.cmd == "send":
            payload = cmd_send(profile_dir)
        else:
            payload = cmd_reset(profile_dir)
    except OverflowError as exc:
        die(str(exc))
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # pragma: no cover
        raise SystemExit(0)
