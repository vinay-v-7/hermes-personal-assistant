#!/usr/bin/env python3
"""List OpenRouter :free models that advertise tools and at least 64K context."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))

from lib.free_models import MIN_CONTEXT, fetch_models, filter_candidates  # noqa: E402


def main() -> int:
    models = fetch_models()
    picked = filter_candidates(models)
    rows = []
    for model in picked:
        rows.append(
            {
                "id": model.get("id"),
                "context_length": model.get("context_length"),
                "name": model.get("name"),
            }
        )
    rows.sort(key=lambda r: (-int(r.get("context_length") or 0), r.get("id") or ""))
    print(json.dumps({"min_context": MIN_CONTEXT, "count": len(rows), "models": rows}, indent=2))
    if len(rows) < 2:
        print("need at least two candidates", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
