"""Phone alerts through public ntfy.sh. Three fixed texts only, no names, no private data.

The topic (env NTFY_TOPIC, a random secret) is never printed or logged.
Alerts go out only when the Mac has been idle IDLE_MINUTES or more: at the desk
the Mac banner is enough. A failed post logs one line and never raises.
Rate limit (a stranger who learns the topic cannot be stopped here, but our own bugs cannot flood the phone):
at most MAX_PER_HOUR alerts an hour and MIN_GAP_S seconds between two. State: `ntfy_state.json`, mode 0600,
in the state dir. Each alert body is JSON signed with the Mac's Ed25519 pair key (see sign_body); the phone
drops unsigned or bad ones. It enforces the same rate limits too."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

import httpx

ASK_TEXT = "A session needs your answer"
DONE_TEXT = "Your job finished"
FAIL_TEXT = "A job failed"
CALL_TEXT = "Kai is calling"  # signed ring text for a Kai call; never carries a question
NUDGE_TEXT = "Kai has a reminder"  # smart-reminder buzz; must equal nudge_send.NUDGE_TEXT
KNOWN_TEXTS = (ASK_TEXT, DONE_TEXT, FAIL_TEXT, CALL_TEXT, NUDGE_TEXT)
IDLE_MINUTES = 3
MAX_PER_HOUR = 6
MIN_GAP_S = 30
ASK_REPEAT_S = 6 * 3600  # one repeated ask alert per project per 6 h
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


SIGN_PREFIX = "kai-alert-v1"


def sign_body(text: str, now: float | None = None) -> str | None:
    """The message body the phone accepts: JSON {"v":1,"t":text,"ts":epoch seconds,"sig":base64}.
    sig is the Ed25519 signature (the Mac pair key) over `kai-alert-v1|<text>|<ts>`. None when the Mac is not paired
    (the phone has no key to check against, so nothing is sent)."""
    from . import phone_link
    pair = phone_link.load_pair()
    if not pair or pair.get("state") != "paired":
        return None
    ts = int(time.time() if now is None else now)
    sk, _ = phone_link.load_keys()
    sig = sk.sign(f"{SIGN_PREFIX}|{text}|{ts}".encode()).signature
    return json.dumps({"v": 1, "t": text, "ts": ts, "sig": phone_link._b64(sig)}, separators=(",", ":"))


def _post(text: str) -> bool:
    t = topic()
    body = sign_body(text)
    if body is None:
        _log("alert not sent (Mac not paired, cannot sign)")
        return False
    try:
        r = httpx.post(f"{_SERVER}/{t}", content=body.encode(), headers={"Title": "Kai"},
                       timeout=_TIMEOUT)
        r.raise_for_status()
        return True
    except Exception as exc:  # never let an alert break a job; the URL holds the topic, so name the type only
        _log(f"post failed ({type(exc).__name__})")
        return False


def _state_path() -> Path:
    from .config import state_dir
    return state_dir() / "ntfy_state.json"


def _load_state() -> dict:
    try:
        d = json.loads(_state_path().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(d: dict) -> None:
    try:
        p = _state_path()
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.chmod(p, 0o600)
    except OSError as exc:
        _log(f"state not saved ({type(exc).__name__})")


def rate_ok(now: float | None = None) -> bool:
    """False when the hour already holds MAX_PER_HOUR alerts or the last one is under MIN_GAP_S old."""
    now = time.time() if now is None else now
    sent = [t for t in _load_state().get("sent", []) if isinstance(t, (int, float)) and now - t < 3600]
    if len(sent) >= MAX_PER_HOUR:
        return False
    return not sent or now - max(sent) >= MIN_GAP_S


def _record_sent(now: float | None = None) -> None:
    now = time.time() if now is None else now
    st = _load_state()
    st["sent"] = [t for t in st.get("sent", []) if isinstance(t, (int, float)) and now - t < 3600] + [now]
    _save_state(st)


def alert(text: str, *, force: bool = False) -> bool:
    """Send one alert. No-op without NTFY_TOPIC. Needs an idle Mac unless force. Obeys the rate limit. True if sent."""
    if text not in KNOWN_TEXTS or not topic():
        return False
    if not force and not mac_is_idle():
        return False
    if not rate_ok():
        _log("alert dropped (rate limit)")
        return False
    if not _post(text):
        return False
    _record_sent()
    return True


def alert_ask(projects: list[str] | None = None, *, repeat: bool = False) -> bool:
    """One ask alert for a whole tick. With [projects] and repeat=True, only projects not alerted in the last
    ASK_REPEAT_S count; if none are due, nothing is sent. Sent alerts stamp each project."""
    if projects is not None and repeat:
        now = time.time()
        last = _load_state().get("ask", {})
        projects = [p for p in projects if now - last.get(p, 0) >= ASK_REPEAT_S]
        if not projects:
            return False
    ok = alert(ASK_TEXT)
    if ok and projects:
        st = _load_state()
        ask = st.get("ask", {}) if isinstance(st.get("ask"), dict) else {}
        now = time.time()
        ask = {k: v for k, v in ask.items() if now - v < ASK_REPEAT_S}
        ask.update({p: now for p in projects})
        st["ask"] = ask
        _save_state(st)
    return ok


def alert_done() -> bool:
    return alert(DONE_TEXT)


def alert_failed() -> bool:
    return alert(FAIL_TEXT)


def alert_call() -> bool:
    """Signed ring text "Kai is calling". call.py already checked the Mac-in-use rule, so no idle check here.
    The same rate limit applies."""
    return alert(CALL_TEXT, force=True)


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
