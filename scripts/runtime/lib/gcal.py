"""Google Calendar helpers. Events only, never invites, never delete."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .clock import add_elapsed, describe, describe_day, local_tz, parse_aware, parse_day
from .envfile import load_dotenv
from .mail import MAILBOX_BOTH, normalize_mailbox, resolve_requested_mailboxes
from .profile import hermes_home, resolve_profile_dir

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
CALENDAR_ID = "primary"
SEND_UPDATES = "none"
AUTH_NEEDED = "auth_needed"


class CalendarError(ValueError):
    pass


def auth_needed(mailbox: str) -> dict[str, str]:
    return {"error": AUTH_NEEDED, "mailbox": mailbox}


def client_secret_path() -> Path:
    return hermes_home() / "google" / "client_secret.json"


def token_path(profile_dir: Path, mailbox: str) -> Path:
    alias = normalize_mailbox(mailbox)
    return profile_dir / "google" / f"token-{alias}.json"


def _google():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise CalendarError(
            "Google Calendar libraries are missing. pip install -r requirements.txt"
        ) from exc
    return Request, Credentials, InstalledAppFlow, build


_CRED_LOCK = threading.Lock()


def load_credentials(profile_dir: Path, mailbox: str) -> Any | None:
    with _CRED_LOCK:  # one refresh and token write at a time within this process
        return _load_credentials(profile_dir, mailbox)


def _load_credentials(profile_dir: Path, mailbox: str) -> Any | None:
    path = token_path(profile_dir, mailbox)
    if not path.is_file():
        return None
    Request, Credentials, _Flow, _build = _google()
    creds = Credentials.from_authorized_user_file(str(path), [CALENDAR_SCOPE])
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            save_credentials(profile_dir, mailbox, creds)
        except Exception:
            return None
    if not creds or not creds.valid:
        return None
    return creds


def save_credentials(profile_dir: Path, mailbox: str, creds: Any) -> Path:
    path = token_path(profile_dir, mailbox)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(creds.to_json(), encoding="utf-8")
    return path


def run_auth(profile_dir: Path, mailbox: str) -> dict[str, Any]:
    alias = normalize_mailbox(mailbox)
    secret = client_secret_path()
    if not secret.is_file():
        raise CalendarError(f"missing OAuth client file: {secret}")
    _Request, _Credentials, InstalledAppFlow, _build = _google()
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), [CALENDAR_SCOPE])
    creds = flow.run_local_server(port=0)
    save_credentials(profile_dir, alias, creds)
    return {"ok": True, "mailbox": alias, "token": str(token_path(profile_dir, alias))}


def build_service(profile_dir: Path, mailbox: str, builder: Callable | None = None) -> Any | dict[str, str]:
    creds = load_credentials(profile_dir, mailbox)
    if creds is None:
        return auth_needed(mailbox)
    if builder is not None:
        return builder(creds)
    _Request, _Credentials, _Flow, build = _google()
    try:
        import google_auth_httplib2
        import httplib2

        http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=15))
        return build("calendar", "v3", http=http, cache_discovery=False)
    except ImportError:
        return build("calendar", "v3", credentials=creds, cache_discovery=False)


def event_body(
    *,
    title: str,
    start: str | None = None,
    end: str | None = None,
    all_day: str | None = None,
    description: str | None = None,
    rrule: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"summary": title}
    if description:
        body["description"] = description
    if all_day:
        day = parse_day(all_day)
        body["start"] = {"date": day.isoformat()}
        body["end"] = {"date": (day + timedelta(days=1)).isoformat()}
    else:
        if not start:
            raise CalendarError("timed events need --start")
        start_dt = parse_aware(start)
        end_dt = parse_aware(end) if end else add_elapsed(start_dt, timedelta(hours=1))
        body["start"] = {
            "dateTime": start_dt.isoformat(timespec="seconds"),
            "timeZone": local_tz().key,
        }
        body["end"] = {
            "dateTime": end_dt.isoformat(timespec="seconds"),
            "timeZone": local_tz().key,
        }
    if rrule:
        rule = rrule if rrule.upper().startswith("RRULE:") else f"RRULE:{rrule}"
        body["recurrence"] = [rule]
    return body


def insert_event(service: Any, body: dict[str, Any]) -> dict[str, Any]:
    return (
        service.events()
        .insert(calendarId=CALENDAR_ID, body=body, sendUpdates=SEND_UPDATES)
        .execute()
    )


def patch_event(service: Any, event_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return (
        service.events()
        .patch(
            calendarId=CALENDAR_ID,
            eventId=event_id,
            body=body,
            sendUpdates=SEND_UPDATES,
        )
        .execute()
    )


def get_event(service: Any, event_id: str) -> dict[str, Any]:
    return service.events().get(calendarId=CALENDAR_ID, eventId=event_id).execute()


def list_raw(service: Any, start: str, end: str) -> list[dict[str, Any]]:
    start_dt = parse_aware(start) if "T" in start else datetime.fromisoformat(start).replace(tzinfo=local_tz())
    end_dt = parse_aware(end) if "T" in end else datetime.fromisoformat(end).replace(tzinfo=local_tz())
    payload = (
        service.events()
        .list(
            calendarId=CALENDAR_ID,
            timeMin=start_dt.isoformat(),
            timeMax=end_dt.isoformat(),
            singleEvents=True,
            orderBy="startTime",
        )
        .execute()
    )
    return list(payload.get("items") or [])


def _event_span(event: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    start = event.get("start") or {}
    end = event.get("end") or {}
    start_raw = start.get("dateTime") or start.get("date")
    end_raw = end.get("dateTime") or end.get("date")
    if not start_raw:
        return None, None
    try:
        start_dt = parse_aware(start_raw) if "T" in str(start_raw) else datetime.fromisoformat(str(start_raw)).replace(tzinfo=local_tz())
        end_dt = (
            parse_aware(end_raw) if end_raw and "T" in str(end_raw)
            else datetime.fromisoformat(str(end_raw)).replace(tzinfo=local_tz()) if end_raw
            else add_elapsed(start_dt, timedelta(hours=1))
        )
    except ValueError:
        return None, None
    return start_dt, end_dt


def describe_event(event: dict[str, Any]) -> str:
    """Fri 6 Nov 2026, 17:00 and the zone name, or Fri 6 Nov 2026 (all day). Converted to the person's zone."""
    start = event.get("start") or {}
    if start.get("dateTime"):
        try:
            return describe(parse_aware(str(start["dateTime"])))
        except ValueError:
            return str(start["dateTime"])
    if start.get("date"):
        try:
            return f"{describe_day(parse_day(str(start['date'])))} (all day)"
        except ValueError:
            return str(start["date"])
    return ""


def flag_conflicts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    spans = [_event_span(event) for event in events]
    out: list[dict[str, Any]] = []
    for index, event in enumerate(events):
        row = dict(event)
        start, end = spans[index]
        conflict = False
        if start and end:
            for other_i, (other_start, other_end) in enumerate(spans):
                if other_i == index or not other_start or not other_end:
                    continue
                if start < other_end and other_start < end:
                    conflict = True
                    break
        row["conflict"] = conflict
        row["when"] = describe_event(event)
        out.append(row)
    return out


def create_event(
    service: Any,
    *,
    title: str,
    start: str | None = None,
    end: str | None = None,
    all_day: str | None = None,
    description: str | None = None,
    rrule: str | None = None,
) -> dict[str, Any]:
    body = event_body(
        title=title,
        start=start,
        end=end,
        all_day=all_day,
        description=description,
        rrule=rrule,
    )
    created = insert_event(service, body)
    return {
        "id": created.get("id"),
        "summary": created.get("summary"),
        "htmlLink": created.get("htmlLink"),
        "when": describe_event(body),
    }


def update_event(service: Any, event_id: str, **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if fields.get("title"):
        body["summary"] = fields["title"]
    if fields.get("description") is not None:
        body["description"] = fields["description"]
    timed = {k: fields.get(k) for k in ("start", "end", "all_day", "rrule") if fields.get(k) is not None}
    if timed:
        body.update(
            event_body(
                title=fields.get("title") or "",
                start=fields.get("start"),
                end=fields.get("end"),
                all_day=fields.get("all_day"),
                description=fields.get("description"),
                rrule=fields.get("rrule"),
            )
        )
        if not fields.get("title"):
            body.pop("summary", None)
    patched = patch_event(service, event_id, body)
    out = {"id": patched.get("id"), "summary": patched.get("summary")}
    if body.get("start"):
        out["when"] = describe_event(body)
    return out


def mark_done(service: Any, event_id: str) -> dict[str, Any]:
    current = get_event(service, event_id)
    title = str(current.get("summary") or "").strip()
    if not title.startswith("Done: "):
        title = f"Done: {title}" if title else "Done:"
    patched = patch_event(service, event_id, {"summary": title})
    return {"id": patched.get("id"), "summary": patched.get("summary")}


def mark_cancelled(service: Any, event_id: str) -> dict[str, Any]:
    current = get_event(service, event_id)
    title = str(current.get("summary") or "").strip()
    if not title.startswith("Cancelled: "):
        title = f"Cancelled: {title}" if title else "Cancelled:"
    patched = patch_event(service, event_id, {"summary": title})
    return {"id": patched.get("id"), "summary": patched.get("summary")}


def list_events(
    *,
    profile_dir: Path | None = None,
    mailbox: str,
    start: str,
    end: str,
    services: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile_dir = profile_dir or resolve_profile_dir()
    wanted = resolve_requested_mailboxes(mailbox, load_dotenv(profile_dir / ".env"))
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for alias in wanted:
        service = (services or {}).get(alias)
        if service is None:
            built = build_service(profile_dir, alias)
            if isinstance(built, dict) and built.get("error") == AUTH_NEEDED:
                errors.append(built)
                continue
            service = built
        items = list_raw(service, start, end)
        for item in items:
            item = dict(item)
            item["mailbox"] = alias
            rows.append(item)
    flagged = flag_conflicts(rows)
    return {"events": flagged, "errors": errors}
