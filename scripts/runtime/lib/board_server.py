"""ThreadingHTTPServer for the visual board. Binds 127.0.0.1 only."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import board_actions, settings, shared_store
from .clock import local_at, parse_day, use_person
from .board_auth import AuthError, validate_init_data
from .envfile import load_dotenv
from .profile import resolve_profile_name

WEB_DIR = Path(__file__).resolve().parent.parent / "board_web"
BODY_LIMIT = 64 * 1024

CSP = (
    "default-src 'self'; "
    "script-src 'self' https://telegram.org; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors https://web.telegram.org"
)

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
}

# Explicit whitelist: every shell module is listed by name. No directory serving.
_JS = "text/javascript; charset=utf-8"
for _name in (
    "js/theme.js",
    "js/tg.js",
    "js/dates.js",
    "js/state.js",
    "js/icons.js",
    "js/api.js",
    "js/ui.js",
    "js/sync.js",
    "js/rows.js",
    "js/actions.js",
    "js/swipe.js",
    "js/views/today.js",
    "js/views/tasks.js",
    "js/views/shared.js",
    "js/views/library.js",
    "js/views/brief.js",
):
    STATIC[f"/{_name}"] = (_name, _JS)


def _shell_version() -> str:
    digest = hashlib.sha256()
    for name in sorted(n for n, _ in STATIC.values() if n != "sw.js"):
        try:
            digest.update((WEB_DIR / name).read_bytes())
        except OSError:
            pass
    return digest.hexdigest()[:10]


class BoardHandler(BaseHTTPRequestHandler):
    profile_dir: Path
    server_version = "HermesBoard/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Quiet by default; board.py can wrap logging if needed.
        pass

    def _send(
        self,
        code: int,
        body: bytes,
        content_type: str,
        *,
        cache: str | None = None,
    ) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        if cache:
            self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(code, raw, "application/json; charset=utf-8", cache="no-store")

    def _error(self, code: int, message: str, extra: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"error": message}
        if extra:
            payload.update(extra)
        self._json(code, payload)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length > BODY_LIMIT:
            raise ValueError("body too large")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype and ctype != "application/json":
            raise ValueError("Content-Type must be application/json")
        raw = self.rfile.read(length) if length else b"{}"
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("body must be a JSON object")
        return data

    def _auth(self) -> dict[str, Any]:
        header = self.headers.get("Authorization") or ""
        # Browsers trim trailing header whitespace, so empty initData ("tma ") arrives as "tma".
        if header == "tma" or header.startswith("tma "):
            init_data = "" if header == "tma" else header[4:].strip()
        else:
            raise AuthError("missing Authorization")
        env = load_dotenv(self.profile_dir / ".env")
        token = env.get("TELEGRAM_BOT_TOKEN") or ""
        allowed = env.get("TELEGRAM_ALLOWED_USERS") or ""
        return validate_init_data(init_data, token, allowed)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path in STATIC:
            name, ctype = STATIC[path]
            file_path = WEB_DIR / name
            if not file_path.is_file():
                self._error(404, "not found")
                return
            body = file_path.read_bytes()
            if name == "sw.js":
                body = body.replace(b"__BOARD_VERSION__", _shell_version().encode())
            self._send(200, body, ctype, cache="no-cache")
            return
        if path == "/healthz":
            self._json(
                200,
                {"ok": True, "profile": resolve_profile_name(self.profile_dir)},
            )
            return
        if not path.startswith("/api/"):
            self._error(404, "not found")
            return
        try:
            self._auth()
        except AuthError as exc:
            self._error(401, str(exc))
            return
        started = time.monotonic()
        try:
            with use_person(resolve_profile_name(self.profile_dir)):
                self._dispatch_get(path, parse_qs(parsed.query))
        except KeyError:
            self._error(404, "not found")
        except ValueError as exc:
            self._error(400, str(exc))
        except Exception:
            logging.exception("GET %s failed", path)
            self._error(500, "internal error")
        finally:
            logging.info("GET %s %.0fms", path, (time.monotonic() - started) * 1000)

    def do_POST(self) -> None:
        self._mutate("POST")

    def do_PATCH(self) -> None:
        self._mutate("PATCH")

    def do_DELETE(self) -> None:
        self._mutate("DELETE")

    def _mutate(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/"):
            self._error(404, "not found")
            return
        try:
            self._auth()
        except AuthError as exc:
            self._error(401, str(exc))
            return
        started = time.monotonic()
        try:
            body = self._read_json() if method != "DELETE" else {}
            if method == "DELETE" and (self.headers.get("Content-Length") or "0") not in {"0", ""}:
                try:
                    body = self._read_json()
                except ValueError:
                    body = {}
            with use_person(resolve_profile_name(self.profile_dir)):
                self._dispatch_mutate(method, path, parse_qs(parsed.query), body)
        except shared_store.VersionConflict as exc:
            self._json(409, {"error": "version conflict", "item": exc.item})
        except KeyError:
            self._error(404, "not found")
        except ValueError as exc:
            self._error(400, str(exc))
        except Exception:
            logging.exception("%s %s failed", method, path)
            self._error(500, "internal error")
        finally:
            logging.info("%s %s %.0fms", method, path, (time.monotonic() - started) * 1000)

    def _dispatch_get(self, path: str, query: dict[str, list[str]]) -> None:
        if path.startswith("/api/shared") and len(settings.slugs()) < 2:
            raise KeyError(path)  # one person: no shared board, so these routes do not exist
        if path == "/api/rev":
            self._json(200, {"rev": board_actions.state_rev(self.profile_dir)})
            return
        if path == "/api/state":
            self._json(200, board_actions.get_state(self.profile_dir))
            return
        if path == "/api/calendar":
            mailbox = (query.get("mailbox") or ["personal"])[0]
            start = (query.get("from") or [""])[0]
            end = (query.get("to") or [""])[0]
            if not start or not end:
                raise ValueError("from and to are required")
            # Whole days in the person's own zone: from midnight to the next midnight.
            start_iso = start if "T" in start else local_at(start, "00:00").isoformat(timespec="seconds")
            next_day = (parse_day(end) + timedelta(days=1)).isoformat() if "T" not in end else end
            end_iso = next_day if "T" in end else local_at(next_day, "00:00").isoformat(timespec="seconds")
            result = board_actions.list_calendar(self.profile_dir, mailbox, start_iso, end_iso)
            if result.get("error") == "auth_needed":
                self._json(200, result)
                return
            self._json(200, result)
            return
        self._error(404, "not found")

    def _dispatch_mutate(
        self,
        method: str,
        path: str,
        query: dict[str, list[str]],
        body: dict[str, Any],
    ) -> None:
        if path.startswith("/api/shared") and len(settings.slugs()) < 2:
            raise KeyError(path)  # one person: no shared board
        confirm = (query.get("confirm") or ["0"])[0] in {"1", "true", "yes"}

        if path == "/api/clientlog" and method == "POST":
            logging.info("client: %s", str(body.get("message") or "")[:500].replace("\n", " "))
            self._json(200, {"ok": True})
            return

        m = re.fullmatch(r"/api/tasks", path)
        if m and method == "POST":
            result = board_actions.add_task(self.profile_dir, **_task_fields(body))
            return self._action_result(result)

        m = re.fullmatch(r"/api/tasks/([^/]+)", path)
        if m and method == "PATCH":
            result = board_actions.edit_task(self.profile_dir, m.group(1), body)
            return self._action_result(result)
        if m and method == "DELETE":
            result = board_actions.delete_task(self.profile_dir, m.group(1), confirm=confirm)
            return self._action_result(result)

        m = re.fullmatch(r"/api/tasks/([^/]+)/done", path)
        if m and method == "POST":
            result = board_actions.done_task(self.profile_dir, m.group(1))
            return self._action_result(result)

        m = re.fullmatch(r"/api/blocks", path)
        if m and method == "POST":
            result = board_actions.add_block(self.profile_dir, body)
            return self._action_result(result)

        m = re.fullmatch(r"/api/blocks/([^/]+)", path)
        if m and method == "PATCH":
            result = board_actions.edit_block(self.profile_dir, m.group(1), body)
            return self._action_result(result)
        if m and method == "DELETE":
            result = board_actions.delete_block(self.profile_dir, m.group(1), confirm=confirm)
            return self._action_result(result)

        m = re.fullmatch(r"/api/events", path)
        if m and method == "POST":
            result = board_actions.create_calendar_event(self.profile_dir, body)
            return self._action_result(result)

        m = re.fullmatch(r"/api/events/(personal|professional)/([^/]+)", path)
        if m and method == "PATCH":
            result = board_actions.edit_calendar_event(
                self.profile_dir, m.group(1), m.group(2), body
            )
            return self._action_result(result)
        if m and method == "DELETE":
            self._error(405, "calendar events are not deleted")
            return

        m = re.fullmatch(r"/api/events/(personal|professional)/([^/]+)/done", path)
        if m and method == "POST":
            result = board_actions.done_calendar_event(
                self.profile_dir, m.group(1), m.group(2)
            )
            return self._action_result(result)

        m = re.fullmatch(r"/api/notes", path)
        if m and method == "POST":
            result = board_actions.add_note(
                self.profile_dir,
                str(body.get("title") or ""),
                str(body.get("body") or ""),
            )
            return self._action_result(result)

        m = re.fullmatch(r"/api/notes/([^/]+)", path)
        if m and method == "PATCH":
            result = board_actions.edit_note(self.profile_dir, m.group(1), body)
            return self._action_result(result)
        if m and method == "DELETE":
            result = board_actions.delete_note(self.profile_dir, m.group(1), confirm=confirm)
            return self._action_result(result)

        m = re.fullmatch(r"/api/lists", path)
        if m and method == "POST":
            result = board_actions.add_list(self.profile_dir, str(body.get("title") or ""))
            return self._action_result(result)

        m = re.fullmatch(r"/api/lists/([^/]+)", path)
        if m and method == "PATCH":
            result = board_actions.edit_list(self.profile_dir, m.group(1), body)
            return self._action_result(result)
        if m and method == "DELETE":
            result = board_actions.delete_list(self.profile_dir, m.group(1), confirm=confirm)
            return self._action_result(result)

        m = re.fullmatch(r"/api/lists/([^/]+)/items", path)
        if m and method == "POST":
            result = board_actions.add_list_item(
                self.profile_dir, m.group(1), str(body.get("text") or "")
            )
            return self._action_result(result)

        m = re.fullmatch(r"/api/lists/([^/]+)/items/([^/]+)", path)
        if m and method == "PATCH":
            result = board_actions.edit_list_item(
                self.profile_dir, m.group(1), m.group(2), body
            )
            return self._action_result(result)
        if m and method == "DELETE":
            result = board_actions.delete_list_item(
                self.profile_dir, m.group(1), m.group(2), confirm=confirm
            )
            return self._action_result(result)

        m = re.fullmatch(r"/api/shared", path)
        if m and method == "POST":
            kind = str(body.get("kind") or "")
            fields = {k: v for k, v in body.items() if k != "kind"}
            result = board_actions.add_shared(self.profile_dir, kind, fields)
            return self._action_result(result)

        m = re.fullmatch(r"/api/shared/([^/]+)", path)
        if m and method == "PATCH":
            if "version" not in body:
                raise ValueError("version is required")
            version = int(body["version"])
            fields = {k: v for k, v in body.items() if k != "version"}
            result = board_actions.edit_shared(self.profile_dir, m.group(1), fields, version)
            return self._action_result(result)
        if m and method == "DELETE":
            result = board_actions.delete_shared(
                self.profile_dir, m.group(1), confirm=confirm
            )
            return self._action_result(result)

        m = re.fullmatch(r"/api/shared/([^/]+)/done", path)
        if m and method == "POST":
            result = board_actions.done_shared(self.profile_dir, m.group(1))
            return self._action_result(result)

        self._error(404, "not found")

    def _action_result(self, result: dict[str, Any]) -> None:
        if result.get("error") == "auth_needed":
            self._json(200, result)
            return
        self._json(200, result)


def _task_fields(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": str(body.get("title") or ""),
        "scope": str(body.get("scope") or "personal"),
        "due": body.get("due"),
        "at": body.get("at"),
        "date_s": body.get("date"),
        "time_s": body.get("time"),
        "priority": str(body.get("priority") or "normal"),
    }


def make_handler(profile_dir: Path) -> type[BoardHandler]:
    class BoundHandler(BoardHandler):
        pass

    BoundHandler.profile_dir = profile_dir
    return BoundHandler


def create_server(profile_dir: Path, host: str, port: int) -> ThreadingHTTPServer:
    handler = make_handler(profile_dir)
    return ThreadingHTTPServer((host, port), handler)
