"""Phone alerts through public ntfy.sh. Two fixed texts only, no names, no private data.

The topic (env NTFY_TOPIC, a random secret) is never printed or logged.
Alerts go out only when the Mac has been idle IDLE_MINUTES or more: at the desk
the Mac banner is enough. A failed post logs one line and never raises."""
from __future__ import annotations

import os
import re
import secrets
import subprocess
from pathlib import Path

import httpx

ASK_TEXT = "A session needs your answer"
DONE_TEXT = "Your job finished"
IDLE_MINUTES = 3
_SERVER = "https://ntfy.sh"
_TIMEOUT = 3.0


def _log(msg: str) -> None:
    print(f"ntfy: {msg}", flush=True)


def topic() -> str:
    return os.environ.get("NTFY_TOPIC", "").strip()


def idle_seconds() -> float | None:
    """Seconds since the last key or mouse input. One cheap ioreg call, no daemon. None if unknown."""
    try:
        out = subprocess.run(["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True,
                             timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
    return int(m.group(1)) / 1e9 if m else None


def mac_is_idle() -> bool:
    secs = idle_seconds()
    return secs is not None and secs >= IDLE_MINUTES * 60


def _post(text: str) -> bool:
    t = topic()
    try:
        r = httpx.post(f"{_SERVER}/{t}", content=text.encode(), headers={"Title": "Kai"},
                       timeout=_TIMEOUT)
        r.raise_for_status()
        return True
    except Exception as exc:  # never let an alert break a job; the URL holds the topic, so name the type only
        _log(f"post failed ({type(exc).__name__})")
        return False


def alert(text: str, *, force: bool = False) -> bool:
    """Send one alert. No-op without NTFY_TOPIC. Needs an idle Mac unless force. True if sent."""
    if text not in (ASK_TEXT, DONE_TEXT) or not topic():
        return False
    if not force and not mac_is_idle():
        return False
    return _post(text)


def alert_ask() -> bool:
    return alert(ASK_TEXT)


def alert_done() -> bool:
    return alert(DONE_TEXT)


def new_topic() -> str:
    """32 random letters and digits."""
    out = ""
    while len(out) < 32:
        out += re.sub(r"[^A-Za-z0-9]", "", secrets.token_urlsafe(32))
    return out[:32]


def setup(env_path: Path | None = None) -> str | None:
    """Create NTFY_TOPIC in .env if unset. Returns the new topic, or None if one exists."""
    path = env_path or (Path.home() / "agentic-os" / ".env")
    text = path.read_text() if path.exists() else ""
    for line in text.splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "NTFY_TOPIC" and v.strip():
            return None
    t = new_topic()
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text + f"NTFY_TOPIC={t}\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return t


def run(action: str) -> int:
    from .config import load_env

    load_env()
    if action == "setup":
        t = setup()
        if t is None:
            print("NTFY_TOPIC is already set in .env. Not changed, not shown.")
            return 0
        print("NTFY_TOPIC created and saved in .env. It reaches the phone when the app next opens.")
        return 0
    if not topic():
        print("NTFY_TOPIC is not set. Run: agentic ntfy setup")
        return 1
    ok = alert(DONE_TEXT, force=True)
    print("test alert sent" if ok else "test alert failed (see the log line above)")
    return 0 if ok else 1
