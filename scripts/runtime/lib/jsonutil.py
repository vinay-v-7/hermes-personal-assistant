"""Fence-tolerant JSON object extraction from model output."""

from __future__ import annotations

import json
import re
from typing import Any


def parse_payload(text: str) -> dict[str, Any] | None:
    blob = (text or "").strip()
    if not blob:
        return None
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", blob, re.S)
    if fence:
        blob = fence.group(1)
    else:
        start = blob.find("{")
        end = blob.rfind("}")
        if start >= 0 and end > start:
            blob = blob[start : end + 1]
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data
