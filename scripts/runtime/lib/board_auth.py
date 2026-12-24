"""Telegram Mini App initData validation for the board API."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import parse_qsl


class AuthError(ValueError):
    pass


def validate_init_data(
    init_data: str,
    bot_token: str,
    allowed_ids: set[str] | list[str] | str,
    now: float | None = None,
    max_age: int = 86400,
) -> dict[str, Any]:
    if not init_data or not bot_token:
        raise AuthError("missing init data or bot token")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received = pairs.pop("hash", None)
    if not received:
        raise AuthError("missing hash")
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    calc = hmac.new(secret, dcs.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received):
        raise AuthError("bad hash")
    try:
        auth_date = int(pairs.get("auth_date") or "0")
    except ValueError as exc:
        raise AuthError("bad auth_date") from exc
    now_ts = int(now if now is not None else time.time())
    if auth_date <= 0 or now_ts - auth_date > max_age:
        raise AuthError("expired")
    user_raw = pairs.get("user") or "{}"
    try:
        user = json.loads(user_raw)
    except json.JSONDecodeError as exc:
        raise AuthError("bad user") from exc
    user_id = str(user.get("id") or "")
    if isinstance(allowed_ids, str):
        allowed = {part.strip() for part in allowed_ids.split(",") if part.strip()}
    else:
        allowed = {str(x).strip() for x in allowed_ids if str(x).strip()}
    if user_id not in allowed:
        raise AuthError("user not allowed")
    return {"user": user, "auth_date": auth_date, "user_id": user_id}
