"""What plays right now: Sonora's state and whether a browser video plays.

One read costs about 1.5 s, so nothing polls. A read starts when the phone mic opens (the phone sends a
"listening" ping) or when a Mac voice command starts. The result goes to a small file. Hands reads that
file (0 ms). A reading older than MAX_AGE_S counts as unknown, never as stale-wrong.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from .config import state_dir

MAX_AGE_S = 10.0
JOIN_S = 2.5  # the longest hands waits for a read already running
_lock = threading.Lock()
_thread: threading.Thread | None = None


def _path() -> Path:
    return state_dir() / "now_playing.json"


def read_now() -> dict:
    """Ask the Mac once. Each field is a short word; unknown when it cannot be read."""
    from . import hands_media, hands_tools

    out = {"sonora": "unknown", "browser": "unknown", "other_audio": False}
    playing = hands_tools.sonora_playing()
    if playing is not None:
        out["sonora"] = "playing" if playing else "paused"
    try:
        tabs = hands_media.browser_tabs(hands_tools._run)
        if tabs is not None:
            out["browser"] = ("playing" if any(t[2] == "playing" for t in tabs)
                              else "paused" if tabs else "none")
        out["other_audio"] = hands_media.audio_playing(hands_tools._run)
    except Exception:
        pass
    return out


READER = read_now  # tests replace this


def _work() -> None:
    try:
        row = {"ts": time.time(), **READER()}
        tmp = _path().with_suffix(".tmp")
        tmp.write_text(json.dumps(row))
        os.replace(tmp, _path())
    except Exception:
        pass  # no file means unknown


def refresh_async() -> bool:
    """Start one background read unless one runs. Returns True when it started a new one."""
    global _thread
    if os.environ.get("NOW_PLAYING") == "0":
        return False
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False
        _thread = threading.Thread(target=_work, name="now-playing", daemon=True)
        _thread.start()
        return True


def latest(max_age: float = MAX_AGE_S, now: float | None = None) -> dict | None:
    """The saved reading when it is fresh, else None."""
    try:
        row = json.loads(_path().read_text())
        age = (now if now is not None else time.time()) - float(row["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not 0 <= age <= max_age:
        return None
    return {k: v for k, v in row.items() if k != "ts"}


def for_prompt() -> dict | str:
    """Value for `now_playing` in the prompt Data: a fresh reading, or the word "unknown"."""
    row = latest()
    if row is None:
        t = _thread
        if t is not None and t.is_alive():
            t.join(JOIN_S)
            row = latest()
    return row if row is not None else "unknown"
