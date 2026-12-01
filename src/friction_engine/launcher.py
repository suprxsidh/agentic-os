"""Runs OUTSIDE the sandbox. Touches no data: no store, tokens, keys or collectors."""
from __future__ import annotations

import subprocess
import sys
import time

from . import killswitch, paths, sandbox

FETCH_EVERY_S = 15 * 60
MAX_RESTARTS_PER_HOUR = 3


def engine_argv(port: int) -> list:
    return sandbox.sandboxed_argv(
        [sys.executable, "-m", "friction_engine.engine", "--probe-port", str(port)])


def fetch_argv() -> list:
    return [sys.executable, "-m", "friction_engine.fetch_gh"]


def supervise(flags_dir, port, *, spawn=subprocess.Popen, now_fn=time.time,
              sleep_fn=time.sleep, tick_s=2, max_loops=None) -> str:
    """Return "killed" when the loop ends."""
    child = spawn(engine_argv(port))
    fetcher = None
    restarts: list[float] = []
    last_fetch = now_fn()
    loops = 0
    try:
        while True:
            if killswitch.is_killed(flags_dir):
                return "killed"
            if max_loops is not None and loops >= max_loops:
                return "max_loops"
            loops += 1
            now = now_fn()
            if child.poll() is not None:
                restarts = [t for t in restarts if now - t < 3600]
                if len(restarts) >= MAX_RESTARTS_PER_HOUR:
                    killswitch.kill(flags_dir, "engine restarted too often")
                    return "killed"
                restarts.append(now)
                child = spawn(engine_argv(port))
            if now - last_fetch >= FETCH_EVERY_S and (fetcher is None or fetcher.poll() is not None):
                last_fetch = now
                fetcher = spawn(fetch_argv())
            sleep_fn(tick_s)
    finally:
        for p in (child, fetcher):
            if p is not None and p.poll() is None:
                p.terminate()


def main() -> int:
    base = paths.ensure_dirs()
    flags = paths.flags_dir()
    srv, port = sandbox.probe_listener()
    try:
        supervise(flags, port)
    finally:
        srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
