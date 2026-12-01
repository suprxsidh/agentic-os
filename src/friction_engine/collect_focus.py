"""Focus collector: one FOCUS event per finished (app, window title) span."""
from __future__ import annotations

import re
import subprocess

from . import killswitch, paths
from .events import Event

MAX_TITLE = 200
MIN_SPAN = 1.0

_QUOTED = re.compile(
    r'"[^"]*"|“[^”]*”|(?<!\w)\'[^\']*\'(?!\w)|‘[^’]*’')
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_HEX = re.compile(r"\b(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{8,}\b|\b0x[0-9a-fA-F]+\b")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_SPACES = re.compile(r"\s+")


def title_shape(title: str) -> str:
    """Replace quoted parts, emails, hex ids and digits with placeholders."""
    s = title[:MAX_TITLE]
    s = _QUOTED.sub("{Q}", s)
    s = _EMAIL.sub("{E}", s)
    s = _UUID.sub("{ID}", s)
    s = _HEX.sub("{ID}", s)
    s = _NUM.sub("{N}", s)
    return _SPACES.sub(" ", s).strip()


_PERM_MARKERS = ("not allowed", "assistive", "-1743", "-1719", "-25211", "not authorized")


def _read_app() -> str | None:
    """Frontmost app name. AppKit first, osascript fallback."""
    try:
        from AppKit import NSWorkspace
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is not None and app.localizedName():
            return str(app.localizedName())
    except Exception:
        pass
    r = subprocess.run(
        ["osascript", "-e",
         'tell application "System Events" to get name of first process '
         'whose frontmost is true'],
        capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        if any(m in r.stderr.lower() for m in _PERM_MARKERS):
            raise PermissionError("no_permission")
        return None
    return r.stdout.strip() or None


def _read_title() -> str | None:
    """Front window title, or None when the app has no window."""
    r = subprocess.run(
        ["osascript", "-e",
         'tell application "System Events" to get name of front window of '
         '(first process whose frontmost is true)'],
        capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        if any(m in r.stderr.lower() for m in _PERM_MARKERS):
            raise PermissionError("no_permission")
        return None
    return r.stdout.strip() or None


class FocusCollector:
    name = "focus"

    def __init__(self, tok, **opts):
        self.tok = tok
        self.last_error: str | None = None
        self._prev: tuple[str, str | None] | None = None
        self._start = 0.0

    def poll(self, now: float) -> list[Event]:
        try:
            if killswitch.is_killed(paths.flags_dir()):
                return []
        except Exception:
            self.last_error = "kill_check_failed"
            return []
        try:
            app = _read_app()
            title = _read_title() if app else None
        except PermissionError:
            self.last_error = "no_permission"
            return []
        except Exception:
            self.last_error = "read_failed"
            return []
        self.last_error = None
        if not app:
            return []
        title = title[:MAX_TITLE] if title else None
        cur = (app, title)
        if self._prev is None:
            self._prev, self._start = cur, now
            return []
        if cur == self._prev:
            return []
        out: list[Event] = []
        dwell = now - self._start
        if dwell >= MIN_SPAN:
            p_app, p_title = self._prev
            out.append(Event(
                t=self._start,
                app=self.tok.tok("app", p_app),
                action="FOCUS",
                source=self.name,
                object=self.tok.tok("title", p_title) if p_title else None,
                shape=self.tok.tok("title_shape", title_shape(p_title))
                if p_title else None,
                dwell=dwell,
            ))
        self._prev, self._start = cur, now
        return out
