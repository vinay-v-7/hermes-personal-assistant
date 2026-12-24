"""Atomic JSON writes and a blocking file lock with a short retry loop."""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .lockfile import ExclusiveFileLock, LockBusy

LOCK_RETRIES = 50
LOCK_SLEEP_SEC = 0.1


def atomic_write_json(path: Path, data: Any) -> None:
    """Write JSON to a temp file in the same directory, then replace *path*."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(10):  # Windows refuses the swap while another process has the file open
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextmanager
def locked(
    path: Path,
    retries: int = LOCK_RETRIES,
    sleep_sec: float = LOCK_SLEEP_SEC,
) -> Iterator[ExclusiveFileLock]:
    """Blocking lock built on ExclusiveFileLock, with a short retry loop."""
    lock = ExclusiveFileLock(Path(path))
    last: LockBusy | None = None
    for _ in range(max(1, retries)):
        try:
            lock.acquire(blocking=False)
        except LockBusy as exc:
            last = exc
            time.sleep(sleep_sec)
            continue
        try:
            yield lock
        finally:
            lock.release()
        return
    raise last or LockBusy(f"lock busy: {path}")
