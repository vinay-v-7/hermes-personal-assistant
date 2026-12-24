"""Telegram Bot API send helpers shared by overflow, docdesk, brief, and topics."""

from __future__ import annotations

import json
import uuid
import urllib.error
import urllib.request
from pathlib import Path

from .overflow_core import OverflowError, split_telegram
from .tgformat import split_html, strip_tags

CAPTION_LIMIT = 1024


def telegram_set_menu_button(
    token: str,
    url: str,
    text: str = "Board",
) -> dict:
    """Set the bot chat menu button to a Mini App URL."""
    api = f"https://api.telegram.org/bot{token}/setChatMenuButton"
    body = {
        "menu_button": {
            "type": "web_app",
            "text": text,
            "web_app": {"url": url},
        }
    }
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        api,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise OverflowError(f"telegram setChatMenuButton failed: {exc} {detail}") from exc
    except urllib.error.URLError as exc:
        raise OverflowError(f"telegram setChatMenuButton failed: {exc}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": True, "raw": raw}


def telegram_send(
    token: str,
    chat_id: str,
    text: str,
    parse_mode: str | None = None,
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    if parse_mode == "HTML":
        chunks = split_html(text)
    else:
        chunks = split_telegram(text)
    for chunk in chunks:
        body = {"chat_id": chat_id, "text": chunk or "(empty overflow result)"}
        if parse_mode:
            body["parse_mode"] = parse_mode
        payload = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if parse_mode == "HTML" and exc.code == 400 and "parse entities" in detail.lower():
                telegram_send(token, chat_id, strip_tags(text), parse_mode=None)
                return
            raise OverflowError(f"telegram delivery failed: {exc} {detail}") from exc
        except urllib.error.URLError as exc:
            raise OverflowError(f"telegram delivery failed: {exc}") from exc


def telegram_send_document(
    token: str,
    chat_id: str,
    path: Path,
    caption: str = "",
    mime: str = "text/markdown",
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendDocument"
    boundary = "----overflow" + uuid.uuid4().hex
    filename = Path(path).name
    data = Path(path).read_bytes()
    body = bytearray()

    def field(name: str, value: str) -> None:
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        )
        body.extend(value.encode("utf-8") + b"\r\n")

    field("chat_id", str(chat_id))
    if caption:
        field("caption", caption[:CAPTION_LIMIT])
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(
        (
            f'Content-Disposition: form-data; name="document"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    body.extend(data + b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    req = urllib.request.Request(
        url,
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise OverflowError(f"telegram document delivery failed: {exc} {detail}") from exc
    except urllib.error.URLError as exc:
        raise OverflowError(f"telegram document delivery failed: {exc}") from exc


def _telegram_send_file(
    token: str,
    chat_id: str,
    path: Path,
    method: str,
    field: str,
    caption: str = "",
    mime: str = "application/octet-stream",
    timeout: int = 120,
) -> None:
    url = f"https://api.telegram.org/bot{token}/{method}"
    boundary = "----tgsend" + uuid.uuid4().hex
    filename = Path(path).name
    data = Path(path).read_bytes()
    body = bytearray()

    def part(name: str, value: str) -> None:
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        body.extend(value.encode("utf-8") + b"\r\n")

    part("chat_id", str(chat_id))
    if caption:
        part("caption", caption[:CAPTION_LIMIT])
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(
        (
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    body.extend(data + b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    req = urllib.request.Request(
        url,
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise OverflowError(f"telegram {method} failed: {exc} {detail}") from exc
    except urllib.error.URLError as exc:
        raise OverflowError(f"telegram {method} failed: {exc}") from exc


def telegram_send_photo(token: str, chat_id: str, path: Path, caption: str = "") -> None:
    _telegram_send_file(token, chat_id, path, "sendPhoto", "photo", caption, "image/jpeg")


def telegram_send_audio(token: str, chat_id: str, path: Path, caption: str = "") -> None:
    mime = "audio/wav" if Path(path).suffix.lower() == ".wav" else "audio/mpeg"
    _telegram_send_file(token, chat_id, path, "sendAudio", "audio", caption, mime)


def telegram_send_video(token: str, chat_id: str, path: Path, caption: str = "") -> None:
    _telegram_send_file(token, chat_id, path, "sendVideo", "video", caption, "video/mp4", timeout=180)
