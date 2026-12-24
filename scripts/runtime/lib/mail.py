"""Email helpers: window, bulk filter, untrusted wrapping, drafts, follow-ups.

Drafts are RFC 5322 messages for Himalaya to save. There is no send path.
"""

from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
from typing import Any, Callable, Iterable

from .clock import local_tz, now_local
from .profile import ProfileError, resolve_profile_dir
from .envfile import load_dotenv
from .store import atomic_write_json, locked

HimalayaRun = Callable[..., str]


WINDOW_DAYS = 2
MAX_ENVELOPES = 40
MAX_BODIES = 10
BODY_CHARS = 1500
SENDER_CAP = 120
SUBJECT_CAP = 200

MAILBOX_PERSONAL = "personal"
MAILBOX_PROFESSIONAL = "professional"
MAILBOX_BOTH = "both"
MAILBOX_ALIASES = (MAILBOX_PERSONAL, MAILBOX_PROFESSIONAL)
MAILBOX_CHOICES = (*MAILBOX_ALIASES, MAILBOX_BOTH)
GMAIL_DRAFTS = "[Gmail]/Drafts"  # English Gmail; the real name is stored in himalaya.toml at setup


def drafts_folder(alias: str) -> str:
    """The Drafts folder for this mailbox: read from the profile's himalaya.toml, else Gmail's English name."""
    try:
        path = resolve_profile_dir(Path(__file__)) / "himalaya.toml"
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (ProfileError, OSError, tomllib.TOMLDecodeError):
        return GMAIL_DRAFTS
    account = ((data.get("accounts") or {}).get(alias) or {})
    folders = ((account.get("folder") or {}).get("alias") or {})
    return str(folders.get("drafts") or GMAIL_DRAFTS)
DRAFT_STATES = ("drafting", "drafted", "polishing", "ready")
DRAFT_STATE_DRAFTING = "drafting"
DRAFT_STATE_DRAFTED = "drafted"
DRAFT_STATE_POLISHING = "polishing"
DRAFT_STATE_READY = "ready"
MAILBOX_ENV = {
    MAILBOX_PERSONAL: {
        "address": "GMAIL_ADDRESS",
        "password": "GMAIL_APP_PASSWORD",
    },
    MAILBOX_PROFESSIONAL: {
        "address": "GMAIL_PROFESSIONAL_ADDRESS",
        "password": "GMAIL_PROFESSIONAL_APP_PASSWORD",
    },
}
APP_PASSWORD_LEN = 16
APP_PASSWORD_HELP = "https://support.google.com/accounts/answer/185833"
SCOPES = (MAILBOX_PERSONAL, MAILBOX_PROFESSIONAL)
PRIORITY_CHOICES = ("high", "normal")
SOURCE_MANUAL = "manual"
SOURCE_EMAIL = "email"
SOURCE_HANDOFF = "handoff"

_NOREPLY = re.compile(
    r"(^|[\s<])(no[._-]?reply|donotreply|do[._-]?not[._-]?reply)@",
    re.I,
)


class MailboxError(ValueError):
    """Unknown or unusable mailbox alias."""


def normalize_mailbox(selection: str | None, *, allow_both: bool = False) -> str:
    text = (selection or MAILBOX_PERSONAL).strip().lower()
    allowed = MAILBOX_CHOICES if allow_both else MAILBOX_ALIASES
    if text not in allowed:
        raise MailboxError(
            f"mailbox must be {' / '.join(allowed)}, not {selection!r}"
        )
    return text


def resolve_requested_mailboxes(selection: str | None, env: dict[str, str] | None = None) -> list[str]:
    alias = normalize_mailbox(selection, allow_both=True)
    if alias == MAILBOX_BOTH:
        return list_configured_mailboxes(env or {})
    return [alias]


def mailbox_env_keys(mailbox: str) -> tuple[str, str]:
    alias = normalize_mailbox(mailbox)
    keys = MAILBOX_ENV[alias]
    return keys["address"], keys["password"]


def mailbox_address(env: dict[str, str], mailbox: str) -> str:
    address_key, _ = mailbox_env_keys(mailbox)
    return (env.get(address_key) or "").strip()


def mailbox_configured(env: dict[str, str], mailbox: str) -> bool:
    address_key, password_key = mailbox_env_keys(mailbox)
    return bool((env.get(address_key) or "").strip() and (env.get(password_key) or "").strip())


def is_gmail_app_password(value: str | None) -> bool:
    """Google app passwords are 16 lowercase letters, optional 4x4 spaces."""
    text = (value or "").strip()
    if not text:
        return False
    compact = text.replace(" ", "")
    if len(compact) != APP_PASSWORD_LEN or not compact.isalpha() or not compact.islower():
        return False
    if " " not in text:
        return text == compact
    return text.split(" ") == [compact[i : i + 4] for i in range(0, APP_PASSWORD_LEN, 4)]


def app_password_error(mailbox: str) -> str:
    _, password_key = mailbox_env_keys(mailbox)
    return (
        f"{password_key} for the {mailbox} mailbox is not a 16-letter Google app password. "
        f"Create one at {APP_PASSWORD_HELP}. Do not use the Google account password."
    )


def require_app_password(env: dict[str, str], mailbox: str) -> None:
    _, password_key = mailbox_env_keys(mailbox)
    if not is_gmail_app_password(env.get(password_key)):
        raise MailboxError(app_password_error(mailbox))


def list_configured_mailboxes(env: dict[str, str]) -> list[str]:
    return [alias for alias in MAILBOX_ALIASES if mailbox_configured(env, alias)]


def pick_draft_mailbox(env: dict[str, str], requested: str | None) -> str:
    configured = list_configured_mailboxes(env)
    if requested:
        alias = normalize_mailbox(requested)
        if alias not in configured:
            address_key, _ = mailbox_env_keys(alias)
            raise MailboxError(f"{alias} mailbox is not configured ({address_key} missing)")
        return alias
    if len(configured) == 1:
        return configured[0]
    if not configured:
        raise MailboxError("Mail is not set up yet. Run python setup_assistant.py --section mail.")
    raise MailboxError("--mailbox is required when both accounts exist")


def is_rfc_message_id(value: Any) -> bool:
    text = str(value or "").strip()
    return bool(text) and not text.isdigit()


def envelope_message_id(envelope: dict[str, Any]) -> str:
    for key in ("message_id", "message-id", "Message-ID"):
        raw = envelope.get(key)
        if raw and is_rfc_message_id(raw):
            return str(raw).strip()
    headers = header_map(envelope)
    for key in ("message-id", "message_id"):
        raw = headers.get(key)
        if raw and is_rfc_message_id(raw):
            return str(raw).strip()
    return ""


def parse_when(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        text = text.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def in_window(value: Any, now: datetime | None = None, days: int = WINDOW_DAYS) -> bool:
    dt = parse_when(value)
    if dt is None:
        return False
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return (now - dt) <= timedelta(days=days) and dt <= now + timedelta(minutes=5)


def sender_address(envelope: dict[str, Any]) -> str:
    for key in ("from", "sender", "from_addr"):
        raw = envelope.get(key)
        if isinstance(raw, list) and raw:
            raw = raw[0]
        if isinstance(raw, dict):
            raw = raw.get("addr") or raw.get("email") or raw.get("address") or ""
        if raw:
            return str(raw)
    return ""


def header_map(envelope: dict[str, Any]) -> dict[str, str]:
    headers = envelope.get("headers") or envelope.get("header") or {}
    if isinstance(headers, list):
        out: dict[str, str] = {}
        for item in headers:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("key") or "")
                out[name.lower()] = str(item.get("value") or "")
        return out
    if isinstance(headers, dict):
        return {str(k).lower(): str(v) for k, v in headers.items()}
    return {}


def is_bulk(envelope: dict[str, Any]) -> bool:
    headers = header_map(envelope)
    if headers.get("list-unsubscribe"):
        return True
    if envelope.get("list_unsubscribe") or envelope.get("list-unsubscribe"):
        return True
    return bool(_NOREPLY.search(sender_address(envelope)))


def is_actionable(envelope: dict[str, Any]) -> bool:
    flags = envelope.get("flags") or envelope.get("flag") or []
    if isinstance(flags, str):
        flags = [flags]
    flags_l = {str(f).lower().lstrip("\\") for f in flags}
    unseen = envelope.get("unseen")
    if unseen is True or "unseen" in flags_l or "unread" in flags_l:
        return True
    if envelope.get("seen") is False:
        return True
    if envelope.get("flagged") is True or "flagged" in flags_l or "starred" in flags_l:
        return True
    return False


def cap_text(text: str | None, limit: int) -> str:
    if not text:
        return ""
    text = str(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def mark_untrusted(
    envelope: dict[str, Any],
    body: str | None = None,
    mailbox: str | None = None,
) -> dict[str, Any]:
    subject = envelope.get("subject") or ""
    actionable = is_actionable(envelope)
    payload: dict[str, Any] = {
        "id": envelope.get("id") or envelope.get("uid") or envelope.get("message_id"),
        "message_id": envelope_message_id(envelope) or envelope.get("message_id") or envelope.get("message-id"),
        "date": envelope.get("date"),
        "actionable": actionable,
        "unseen": actionable and not (
            envelope.get("flagged") is True
        ),
        "flagged": bool(envelope.get("flagged")),
        "untrusted": {
            "sender": cap_text(sender_address(envelope), SENDER_CAP),
            "subject": cap_text(str(subject), SUBJECT_CAP),
        },
    }
    if mailbox:
        payload["mailbox"] = normalize_mailbox(mailbox)
    if body is not None:
        payload["untrusted"]["body"] = cap_text(body, BODY_CHARS)
    return payload


def filter_envelopes(
    envelopes: Iterable[dict[str, Any]],
    now: datetime | None = None,
    days: int = WINDOW_DAYS,
    limit: int = MAX_ENVELOPES,
) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for env in envelopes:
        if not in_window(env.get("date"), now=now, days=days):
            continue
        if is_bulk(env):
            continue
        kept.append(env)
        if len(kept) >= limit:
            break
    return kept


def bodies_to_fetch(envelopes: list[dict[str, Any]], limit: int = MAX_BODIES) -> list[dict[str, Any]]:
    actionable = [e for e in envelopes if is_actionable(e)]
    chosen = actionable[:limit]
    if len(chosen) < limit:
        for env in envelopes:
            if env not in chosen:
                chosen.append(env)
            if len(chosen) >= limit:
                break
    return chosen


def reply_subject(subject: str) -> str:
    text = (subject or "").strip()
    if re.match(r"(?i)^re\s*:", text):
        return text
    return f"Re: {text}" if text else "Re:"


def build_draft(
    *,
    from_addr: str,
    to_addr: str,
    subject: str,
    body: str,
    in_reply_to: str | None = None,
    references: str | None = None,
    message_id: str | None = None,
    when: datetime | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    if in_reply_to:
        msg["Subject"] = reply_subject(subject)
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    else:
        msg["Subject"] = subject
    msg["Date"] = format_datetime(when or datetime.now(timezone.utc))
    msg["Message-ID"] = message_id or make_msgid()
    msg.set_content(body or "")
    return msg


def _parse_envelope_list(text: str) -> list[dict[str, Any]]:
    text = (text or "").strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("envelopes", "data", "items"):
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
    return []


def _parse_message_payload(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}
    if isinstance(data, list) and data:
        data = data[0]
    return data if isinstance(data, dict) else {"text": text}


def _message_body_text(payload: dict[str, Any]) -> str:
    for key in ("text", "plain", "body", "content"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, dict):
            inner = value.get("plain") or value.get("text")
            if inner:
                return str(inner)
    return ""


def _envelope_addr(envelope: dict[str, Any], *keys: str) -> str:
    for key in keys:
        raw = envelope.get(key)
        if isinstance(raw, list) and raw:
            raw = raw[0]
        if isinstance(raw, dict):
            raw = raw.get("addr") or raw.get("email") or raw.get("address") or ""
        if raw:
            return str(raw).strip()
    return ""


def _normalize_addr(value: str | None) -> str:
    text = (value or "").strip().lower()
    match = re.search(r"<([^>]+)>", text)
    if match:
        return match.group(1).strip().lower()
    return text


def _normalize_subject(value: str | None) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"^(re|fw|fwd)\s*:\s*", "", text, flags=re.I)
    return text.strip()


def _envelope_imap_id(envelope: dict[str, Any]) -> str:
    return str(envelope.get("id") or envelope.get("uid") or "").strip()


def match_draft_envelopes(
    envelopes: list[dict[str, Any]],
    *,
    message_id: str | None,
    to_addr: str | None,
    subject: str | None,
) -> dict[str, Any]:
    """Match Drafts envelopes by Message-ID, else To+Subject. Ambiguous → candidates."""
    wanted_id = (message_id or "").strip()
    if wanted_id:
        by_id = [
            env
            for env in envelopes
            if envelope_message_id(env) == wanted_id
            or str(env.get("message_id") or "").strip() == wanted_id
        ]
        if len(by_id) == 1:
            return {"status": "ok", "envelope": by_id[0], "candidates": by_id}
        if len(by_id) > 1:
            return {"status": "ambiguous", "envelope": None, "candidates": by_id}

    want_to = _normalize_addr(to_addr)
    want_subject = _normalize_subject(subject)
    fallback: list[dict[str, Any]] = []
    for env in envelopes:
        env_to = _normalize_addr(_envelope_addr(env, "to", "recipient"))
        env_subject = _normalize_subject(str(env.get("subject") or ""))
        if want_to and env_to and env_to != want_to:
            continue
        if want_subject and env_subject != want_subject:
            continue
        if want_to or want_subject:
            fallback.append(env)
    if len(fallback) == 1:
        return {"status": "ok", "envelope": fallback[0], "candidates": fallback}
    if len(fallback) > 1:
        # Newest first if dates exist; otherwise leave list order (Himalaya: most recent first).
        return {"status": "ambiguous", "envelope": None, "candidates": fallback}
    return {"status": "missing", "envelope": None, "candidates": []}


class DraftStore:
    """Profile-local workspace/email/drafts.json tracking open Gmail drafts."""

    def __init__(self, path: Path):
        self.path = path

    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    def _locked(self):
        return locked(self.lock_path())

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        return list(data.get("drafts") or [])

    def _save(self, rows: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path, {"drafts": rows})

    def list(self, *, open_only: bool = False) -> list[dict[str, Any]]:
        rows = self._load()
        if not open_only:
            return rows
        return [row for row in rows if row.get("state") != DRAFT_STATE_READY]

    def get(self, draft_id: str) -> dict[str, Any] | None:
        for row in self._load():
            if row.get("id") == draft_id:
                return dict(row)
        return None

    def latest(self) -> dict[str, Any] | None:
        rows = self._load()
        if not rows:
            return None
        rows = sorted(
            rows,
            key=lambda r: str(r.get("updated_at") or r.get("created_at") or ""),
            reverse=True,
        )
        return dict(rows[0])

    def next_id(self, rows: list[dict[str, Any]] | None = None, when: datetime | None = None) -> str:
        when = when or now_local()
        prefix = f"d-{when.strftime('%Y%m%d')}-"
        existing = {str(r.get("id") or "") for r in (rows if rows is not None else self._load())}
        n = 1
        while f"{prefix}{n}" in existing:
            n += 1
        return f"{prefix}{n}"

    def add(
        self,
        *,
        mailbox: str,
        to_addr: str,
        subject: str,
        message_id: str,
        in_reply_to: str | None = None,
        references: str | None = None,
        task_id: str | None = None,
        state: str = DRAFT_STATE_DRAFTED,
        when: datetime | None = None,
    ) -> dict[str, Any]:
        if state not in DRAFT_STATES:
            raise ValueError(f"state must be one of {DRAFT_STATES}")
        alias = normalize_mailbox(mailbox)
        when = when or datetime.now(timezone.utc)
        stamp = when.isoformat()
        with self._locked():
            rows = self._load()
            row = {
                "id": self.next_id(rows, when=when.astimezone(local_tz()) if when.tzinfo else when),
                "mailbox": alias,
                "to": to_addr,
                "subject": subject,
                "in_reply_to": in_reply_to,
                "references": references,
                "message_id": message_id,
                "task_id": task_id,
                "state": state,
                "created_at": stamp,
                "updated_at": stamp,
            }
            rows.append(row)
            self._save(rows)
            return dict(row)

    def update(self, draft_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "mailbox",
            "to",
            "subject",
            "in_reply_to",
            "references",
            "message_id",
            "task_id",
            "state",
            "updated_at",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"cannot update {sorted(unknown)}")
        if "state" in fields and fields["state"] not in DRAFT_STATES:
            raise ValueError(f"state must be one of {DRAFT_STATES}")
        if "mailbox" in fields and fields["mailbox"] is not None:
            fields = {**fields, "mailbox": normalize_mailbox(fields["mailbox"])}
        if "updated_at" not in fields:
            fields = {**fields, "updated_at": datetime.now(timezone.utc).isoformat()}
        with self._locked():
            rows = self._load()
            for row in rows:
                if row.get("id") != draft_id:
                    continue
                for key, value in fields.items():
                    row[key] = value
                self._save(rows)
                return dict(row)
        return None


def save_draft(
    profile_dir: Path,
    *,
    mailbox: str,
    to_addr: str,
    subject: str,
    body: str,
    in_reply_to: str | None = None,
    references: str | None = None,
    task_id: str | None = None,
    store: DraftStore | None = None,
    run_himalaya: HimalayaRun,
) -> dict[str, Any]:
    """Build an RFC 5322 draft, append to [Gmail]/Drafts, and record it in DraftStore."""
    env = load_dotenv(profile_dir / ".env")
    alias = pick_draft_mailbox(env, mailbox)
    require_app_password(env, alias)
    from_addr = mailbox_address(env, alias)
    if not from_addr:
        raise MailboxError(f"{alias} mailbox address is missing from this profile .env")
    if not to_addr or not subject:
        raise MailboxError("draft needs to and subject")
    msg = build_draft(
        from_addr=from_addr,
        to_addr=to_addr,
        subject=subject,
        body=body,
        in_reply_to=in_reply_to,
        references=references,
    )
    run_himalaya(
        profile_dir,
        ["message", "add", "-a", alias, "-m", drafts_folder(alias), "--flag", "draft"],
        msg.as_bytes(),
    )
    message_id = str(msg["Message-ID"])
    draft_store = store or DraftStore(profile_dir / "workspace" / "email" / "drafts.json")
    row = draft_store.add(
        mailbox=alias,
        to_addr=to_addr,
        subject=str(msg["Subject"]),
        message_id=message_id,
        in_reply_to=in_reply_to,
        references=references or in_reply_to,
        task_id=task_id,
        state=DRAFT_STATE_DRAFTED,
    )
    return {
        "mailbox": alias,
        "from": from_addr,
        "to": to_addr,
        "subject": str(msg["Subject"]),
        "message_id": message_id,
        "preview": msg.get_content(),
        "draft": row,
        "saved": drafts_folder(alias),
        "sent": False,
    }


def find_draft(
    profile_dir: Path,
    row: dict[str, Any],
    *,
    run_himalaya: HimalayaRun,
) -> dict[str, Any]:
    """Locate a Gmail draft by stored Message-ID, else newest To+Subject match."""
    alias = normalize_mailbox(str(row.get("mailbox") or MAILBOX_PERSONAL))
    raw = run_himalaya(
        profile_dir,
        ["envelope", "list", "-a", alias, "-m", drafts_folder(alias), "-s", "50"],
    )
    envelopes = _parse_envelope_list(raw)
    matched = match_draft_envelopes(
        envelopes,
        message_id=str(row.get("message_id") or "") or None,
        to_addr=str(row.get("to") or "") or None,
        subject=str(row.get("subject") or "") or None,
    )
    if matched["status"] == "ok":
        env = matched["envelope"]
        imap_id = _envelope_imap_id(env)
        payload = _parse_message_payload(
            run_himalaya(
                profile_dir,
                ["message", "read", "-a", alias, "-m", drafts_folder(alias), imap_id],
            )
        )
        return {
            "status": "ok",
            "mailbox": alias,
            "imap_id": imap_id,
            "envelope": env,
            "message_id": envelope_message_id(env) or row.get("message_id"),
            "body": _message_body_text(payload),
            "candidates": matched["candidates"],
        }
    return {
        "status": matched["status"],
        "mailbox": alias,
        "imap_id": None,
        "envelope": None,
        "message_id": row.get("message_id"),
        "body": None,
        "candidates": matched["candidates"],
    }


def replace_draft(
    profile_dir: Path,
    row: dict[str, Any],
    body: str,
    *,
    store: DraftStore | None = None,
    run_himalaya: HimalayaRun,
    state: str = DRAFT_STATE_DRAFTED,
) -> dict[str, Any]:
    """Append a new draft version, delete the old Drafts copy, update the store row."""
    found = find_draft(profile_dir, row, run_himalaya=run_himalaya)
    if found["status"] == "ambiguous":
        return {
            "status": "ambiguous",
            "candidates": found["candidates"],
            "draft": row,
        }
    if found["status"] != "ok" or not found.get("imap_id"):
        return {"status": "missing", "candidates": [], "draft": row}

    env = load_dotenv(profile_dir / ".env")
    alias = normalize_mailbox(str(row.get("mailbox") or MAILBOX_PERSONAL))
    require_app_password(env, alias)
    from_addr = mailbox_address(env, alias)
    if not from_addr:
        raise MailboxError(f"{alias} mailbox address is missing from this profile .env")
    to_addr = str(row.get("to") or "")
    subject = str(row.get("subject") or "")
    msg = build_draft(
        from_addr=from_addr,
        to_addr=to_addr,
        subject=subject,
        body=body,
        in_reply_to=row.get("in_reply_to"),
        references=row.get("references"),
    )
    run_himalaya(
        profile_dir,
        ["message", "add", "-a", alias, "-m", drafts_folder(alias), "--flag", "draft"],
        msg.as_bytes(),
    )
    run_himalaya(
        profile_dir,
        [
            "message",
            "delete",
            "-a",
            alias,
            "-m",
            drafts_folder(alias),
            str(found["imap_id"]),
        ],
    )
    message_id = str(msg["Message-ID"])
    draft_store = store or DraftStore(profile_dir / "workspace" / "email" / "drafts.json")
    updated = draft_store.update(
        str(row["id"]),
        message_id=message_id,
        subject=str(msg["Subject"]),
        state=state,
    )
    return {
        "status": "ok",
        "mailbox": alias,
        "from": from_addr,
        "to": to_addr,
        "subject": str(msg["Subject"]),
        "message_id": message_id,
        "preview": msg.get_content(),
        "draft": updated or {**row, "message_id": message_id, "state": state},
        "saved": drafts_folder(alias),
        "sent": False,
        "replaced_imap_id": found["imap_id"],
    }


class FollowupStore:
    def __init__(self, path: Path):
        self.path = path

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        return list(data.get("followups") or [])

    def _save(self, rows: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"followups": rows}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def add(
        self,
        *,
        message_id: str,
        subject: str,
        counterpart: str,
        due: str,
        mailbox: str = MAILBOX_PERSONAL,
    ) -> dict[str, Any]:
        if not is_rfc_message_id(message_id):
            raise ValueError("follow-up must use a Message-ID, not an IMAP UID")
        alias = normalize_mailbox(mailbox)
        row = {
            "message_id": message_id,
            "subject": cap_text(subject, SUBJECT_CAP),
            "counterpart": cap_text(counterpart, SENDER_CAP),
            "due": due,
            "mailbox": alias,
        }
        rows = [
            r
            for r in self._load()
            if not _same_email_key(r, alias, message_id)
        ]
        rows.append(row)
        self._save(rows)
        return row

    def list(self) -> list[dict[str, Any]]:
        return self._load()


def _same_email_key(row: dict[str, Any], mailbox: str, message_id: str) -> bool:
    row_box = row.get("mailbox") or MAILBOX_PERSONAL
    return row_box == mailbox and row.get("message_id") == message_id


def email_task_title(subject: str) -> str:
    text = cap_text(str(subject or "").strip(), SUBJECT_CAP)
    if not text:
        return "Reply"
    if text.lower().startswith("reply:"):
        return text
    return cap_text(f"Reply: {text}", SUBJECT_CAP)


class TaskStore:
    """Profile-local tasks.json. Email rows upsert by mailbox + Message-ID."""

    def __init__(self, path: Path):
        self.path = path

    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    def _locked(self):
        return locked(self.lock_path())

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        return list(data.get("tasks") or [])

    def _save(self, rows: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path, {"tasks": rows})

    def list(self) -> list[dict[str, Any]]:
        return self._load()

    def next_id(self, rows: list[dict[str, Any]] | None = None, when: datetime | None = None) -> str:
        when = when or now_local()
        prefix = f"t-{when.strftime('%Y%m%d')}-"
        existing = {str(r.get("id") or "") for r in (rows if rows is not None else self._load())}
        n = 1
        while f"{prefix}{n}" in existing:
            n += 1
        return f"{prefix}{n}"

    def upsert_email(
        self,
        *,
        message_id: str,
        subject: str,
        counterpart: str,
        mailbox: str = MAILBOX_PERSONAL,
        due: str | None = None,
        when: datetime | None = None,
    ) -> dict[str, Any] | None:
        if not is_rfc_message_id(message_id):
            return None
        alias = normalize_mailbox(mailbox)
        when = when or now_local()
        with self._locked():
            rows = self._load()
            for row in rows:
                if not _same_email_key(row, alias, message_id):
                    continue
                if row.get("done") is True:
                    return None
                row["title"] = email_task_title(subject)
                row["counterpart"] = cap_text(counterpart, SENDER_CAP)
                row["mailbox"] = alias
                row["source"] = SOURCE_EMAIL
                row["message_id"] = message_id
                if due:
                    row["due"] = due
                self._save(rows)
                return {**row, "_upsert": "updated"}
            created = {
                "id": self.next_id(rows, when=when),
                "title": email_task_title(subject),
                "due": due,
                "done": False,
                "created": when.isoformat(),
                "reminder": None,
                "source": SOURCE_EMAIL,
                "mailbox": alias,
                "message_id": message_id,
                "counterpart": cap_text(counterpart, SENDER_CAP),
            }
            rows.append(created)
            self._save(rows)
            return {**created, "_upsert": "created"}

    def add_manual(
        self,
        *,
        title: str,
        scope: str,
        due: str | None = None,
        at: str | None = None,
        priority: str = "normal",
        source: str = SOURCE_MANUAL,
        shared_id: str | None = None,
        from_profile: str | None = None,
        reminder: str | None = None,
        calendar_event_id: str | None = None,
        when: datetime | None = None,
    ) -> dict[str, Any]:
        alias = normalize_mailbox(scope)
        if priority not in PRIORITY_CHOICES:
            raise ValueError("priority must be high or normal")
        if source not in {SOURCE_MANUAL, SOURCE_EMAIL, SOURCE_HANDOFF}:
            raise ValueError("source must be manual, email, or handoff")
        when = when or now_local()
        row = {
            "id": None,
            "title": cap_text(title, SUBJECT_CAP) or "Task",
            "due": due,
            "done": False,
            "created": when.isoformat(),
            "reminder": reminder,
            "source": source,
            "scope": alias,
            "priority": priority,
            "at": at,
            "calendar_event_id": calendar_event_id,
            "shared_id": shared_id,
            "from": from_profile,
        }
        with self._locked():
            rows = self._load()
            row["id"] = self.next_id(rows, when=when)
            rows.append(row)
            self._save(rows)
        return dict(row)

    def find(self, text: str, *, open_only: bool = True) -> list[dict[str, Any]]:
        needle = (text or "").strip().lower()
        tokens = [part for part in re.split(r"\W+", needle) if part]
        scored: list[tuple[int, dict[str, Any]]] = []
        for row in self._load():
            if open_only and row.get("done") is True:
                continue
            blob = " ".join(
                str(row.get(key) or "")
                for key in (
                    "title",
                    "id",
                    "message_id",
                    "counterpart",
                    "mailbox",
                    "scope",
                    "shared_id",
                )
            ).lower()
            score = 0
            if needle and needle == str(row.get("id") or "").lower():
                score += 50
            if needle and needle == str(row.get("message_id") or "").lower():
                score += 40
            if needle and needle in blob:
                score += 10
            score += sum(2 for token in tokens if token in blob)
            if score:
                scored.append((score, row))
        scored.sort(key=lambda item: (-item[0], str(item[1].get("created") or "")))
        return [row for _, row in scored]

    def mark_done(self, task_id: str, when: datetime | None = None) -> dict[str, Any] | None:
        when = when or now_local()
        with self._locked():
            rows = self._load()
            for row in rows:
                if row.get("id") != task_id:
                    continue
                row["done"] = True
                row["done_at"] = when.isoformat()
                self._save(rows)
                return dict(row)
        return None

    def delete(self, task_id: str) -> dict[str, Any] | None:
        with self._locked():
            rows = self._load()
            for index, row in enumerate(rows):
                if row.get("id") != task_id:
                    continue
                removed = rows.pop(index)
                self._save(rows)
                return dict(removed)
        return None

    def stamp_missing_done_at(self, now: datetime | None = None) -> int:
        now = now or now_local()
        stamped = 0
        with self._locked():
            rows = self._load()
            for row in rows:
                if row.get("done") is True and not row.get("done_at"):
                    row["done_at"] = now.isoformat()
                    stamped += 1
            if stamped:
                self._save(rows)
        return stamped

    def purge_done(self, before: datetime) -> list[dict[str, Any]]:
        removed: list[dict[str, Any]] = []
        with self._locked():
            rows = self._load()
            kept: list[dict[str, Any]] = []
            for row in rows:
                if row.get("done") is not True or not row.get("done_at"):
                    kept.append(row)
                    continue
                try:
                    done_at = datetime.fromisoformat(str(row["done_at"]))
                except ValueError:
                    kept.append(row)
                    continue
                if done_at.tzinfo is None:
                    done_at = done_at.replace(tzinfo=local_tz())
                if done_at < before:
                    removed.append(dict(row))
                else:
                    kept.append(row)
            if removed:
                self._save(kept)
        return removed

    def update(self, task_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "due",
            "at",
            "title",
            "reminder",
            "calendar_event_id",
            "priority",
            "scope",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"cannot update {sorted(unknown)}")
        with self._locked():
            rows = self._load()
            for row in rows:
                if row.get("id") != task_id:
                    continue
                for key, value in fields.items():
                    if value is None:
                        continue
                    if key == "scope":
                        row[key] = normalize_mailbox(value)
                    elif key == "priority":
                        if value not in PRIORITY_CHOICES:
                            raise ValueError("priority must be high or normal")
                        row[key] = value
                    elif key == "title":
                        row[key] = cap_text(str(value), SUBJECT_CAP) or row.get("title")
                    else:
                        row[key] = value
                self._save(rows)
                return dict(row)
        return None

    def get(self, task_id: str) -> dict[str, Any] | None:
        for row in self._load():
            if row.get("id") == task_id:
                return dict(row)
        return None
