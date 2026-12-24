import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from lib.board_auth import AuthError, validate_init_data


def _sign(pairs: dict, token: str) -> str:
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()


def _init_data(user_id: int, token: str, *, auth_date: int | None = None, tamper: bool = False) -> str:
    pairs = {
        "auth_date": str(auth_date if auth_date is not None else int(time.time())),
        "user": json.dumps({"id": user_id, "first_name": "T"}),
    }
    digest = _sign(pairs, token)
    if tamper:
        digest = "0" * 64
    return urlencode({**pairs, "hash": digest})


def test_valid_init_data_passes():
    token = "123:ABC"
    data = _init_data(42, token)
    out = validate_init_data(data, token, "42,99")
    assert out["user_id"] == "42"


def test_tampered_hash_fails():
    token = "123:ABC"
    data = _init_data(42, token, tamper=True)
    with pytest.raises(AuthError, match="hash"):
        validate_init_data(data, token, {"42"})


def test_expired_auth_date_fails():
    token = "123:ABC"
    data = _init_data(42, token, auth_date=int(time.time()) - 100000)
    with pytest.raises(AuthError, match="expired"):
        validate_init_data(data, token, "42", now=time.time(), max_age=86400)


def test_user_not_allowed_fails():
    token = "123:ABC"
    data = _init_data(7, token)
    with pytest.raises(AuthError, match="not allowed"):
        validate_init_data(data, token, "42,99")
