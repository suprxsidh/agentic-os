"""Browser collector: active tab URL of the frontmost browser. Never reads titles or page content."""
from __future__ import annotations

import hashlib
import re
import subprocess

from . import killswitch, paths
from .events import Event

BROWSERS = {
    "Arc": 'tell application "Arc" to return URL of active tab of front window',
    "Google Chrome": 'tell application "Google Chrome" to return URL of active tab of front window',
    "Brave Browser": 'tell application "Brave Browser" to return URL of active tab of front window',
    "Safari": 'tell application "Safari" to return URL of front document',
}
_QUERY_KEYS = ("q", "query", "search_query", "keywords")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX = re.compile(r"^[0-9a-fA-F]{8,}$")
_B64 = re.compile(r"^[A-Za-z0-9_\-+=]{16,}$")


def _split(url: str):
    """Return (host, path, query) with scheme and fragment dropped. No urllib (sandbox rule)."""
    u = url.strip().split("#", 1)[0]
    if "://" in u:
        u = u.split("://", 1)[1]
    query = ""
    if "?" in u:
        u, query = u.split("?", 1)
    host, _, path = u.partition("/")
    return host.lower(), "/" + path, query


def _unquote(s: str) -> str:
    s = s.replace("+", " ")
    return re.sub(r"%([0-9a-fA-F]{2})",
                  lambda m: chr(int(m.group(1), 16)), s) if "%" in s else s


def _looks_like_id(seg: str) -> bool:
    if not seg:
        return False
    if seg.isdigit() or _UUID.match(seg) or _HEX.match(seg):
        return True
    has_digit = any(c.isdigit() for c in seg)
    if has_digit and ("-" in seg or "_" in seg):
        return True
    if _B64.match(seg) and (has_digit or (seg != seg.lower() and seg != seg.upper())):
        return True
    return False


def url_shape(url: str) -> str:
    host, path, query = _split(url)
    segs = [("{ID}" if _looks_like_id(s) else s) for s in path.split("/") if s]
    out = host + ("/" + "/".join(segs) if segs else "/")
    if path.endswith("/") and segs:
        out += "/"
    if query:
        keys = sorted({p.split("=", 1)[0] for p in query.split("&") if p})
        if keys:
            out += "?" + "&".join(keys)
    return out


def strip_fragment(url: str) -> str:
    return url.strip().split("#", 1)[0]


def _is_search(url: str) -> bool:
    _, path, _ = _split(url)
    return path.rstrip("/").lower().endswith("/search") or path.lower().startswith("/search")


def query_text(url: str) -> str | None:
    _, _, query = _split(url)
    params = {}
    for p in query.split("&"):
        if not p:
            continue
        k, _, v = p.partition("=")
        params.setdefault(k, v)
    for key in _QUERY_KEYS:
        v = _unquote(params.get(key, "")).strip()
        if v:
            return v
    return None


def _query_digest(text: str) -> str:
    norm = " ".join(text.lower().split())
    return hashlib.sha256(norm.encode()).hexdigest()


def _default_frontmost() -> str | None:
    from AppKit import NSWorkspace
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return str(app.localizedName()) if app else None


def _default_run(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True,
                       text=True, timeout=5)
    if r.returncode != 0:
        raise RuntimeError("osascript")
    return r.stdout.strip()


class BrowserCollector:
    name = "browser"

    def __init__(self, tok, frontmost=None, run=None, **opts):
        self.tok = tok
        self._frontmost = frontmost or _default_frontmost
        self._run = run or _default_run
        self.last_error: str | None = None
        self._cur: tuple[str, str, float] | None = None  # browser, url, start

    def poll(self, now: float) -> list[Event]:
        self.last_error = None
        if killswitch.is_killed(paths.flags_dir()):
            return []
        try:
            front = self._frontmost()
        except Exception:
            self.last_error = "no_frontmost"
            return []
        script = BROWSERS.get(front or "")
        if script is None:
            return []
        try:
            url = strip_fragment(self._run(script) or "")
        except Exception:
            self.last_error = "no_permission"
            return []
        if not url:
            return []
        if self._cur is None:
            self._cur = (front, url, now)
            return []
        if self._cur[1] == url and self._cur[0] == front:
            return []
        ev = self._finish(self._cur, now)
        self._cur = (front, url, now)
        return [ev]

    def _finish(self, cur, now: float) -> Event:
        browser, url, start = cur
        text = query_text(url)
        is_query = text is not None or _is_search(url)
        value = None
        if text is not None:
            value = self.tok.tok("query_hash", _query_digest(text))
        return Event(
            t=start,
            app=self.tok.tok("app", browser),
            action="QUERY" if is_query else "FOCUS",
            source=self.name,
            object=self.tok.tok("url", url),
            shape=self.tok.tok("url_shape", url_shape(url)),
            dwell=max(0.0, now - start),
            value=value,
        )
