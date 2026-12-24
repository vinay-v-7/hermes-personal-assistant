import subprocess
import sys
# A Windows venv's python.exe is a launcher. Killing it leaves the real child holding the lock,
# so the test starts the base interpreter directly.
from pathlib import Path

from lib.lockfile import ExclusiveFileLock, LockBusy


HOLDER = r"""
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[2])
from lib.lockfile import ExclusiveFileLock

lock = ExclusiveFileLock(Path(sys.argv[1]))
lock.acquire(blocking=False)
print("held", flush=True)
sys.stdin.read()
"""


def test_second_holder_is_rejected(tmp_path):
    path = tmp_path / "worker.lock"
    first = ExclusiveFileLock(path)
    first.acquire(blocking=False)
    try:
        second = ExclusiveFileLock(path)
        try:
            second.acquire(blocking=False)
            raise AssertionError("second acquire should fail")
        except LockBusy:
            pass
    finally:
        first.release()


def test_lock_releases_when_holder_is_killed(tmp_path):
    path = tmp_path / "worker.lock"
    runtime = Path(__file__).resolve().parents[2] / "scripts" / "runtime"
    proc = subprocess.Popen(
        [getattr(sys, "_base_executable", sys.executable), "-c", HOLDER, str(path), str(runtime)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    line = proc.stdout.readline()
    assert "held" in line
    proc.kill()
    proc.wait(timeout=10)
    lock = ExclusiveFileLock(path)
    lock.acquire(blocking=False)
    lock.release()
