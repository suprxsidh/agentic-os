"""Clipboard collector. Sees COPY only; never stores clipboard content.

PASTE cannot be seen without a key monitor, so it is not faked. The carry
detector pairs a COPY in app A with the next FOCUS/EDIT in app B.

The first poll only records the change count (the clipboard that existed
before capture started is ignored). Needs no macOS permission for polling
the pasteboard; the frontmost app name uses NSWorkspace (no permission).
"""
from __future__ import annotations

import hashlib
import re

from . import killswitch, paths
from .events import Event

_MAX_BYTES = 1024 * 1024
_URL = re.compile(r"^(https?|ftp)://\S+$", re.I)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_NUM = re.compile(r"^[+-]?[\d.,\s]*\d[\d.,\s]*%?$")
_IMG_TYPES = ("public.png", "public.tiff", "public.jpeg", "public.image")
_FILE_TYPES = ("public.file-url", "NSFilenamesPboardType")
_TEXT_TYPES = ("public.utf8-plain-text", "NSStringPboardType")


def classify_text(text: str) -> str:
    s = text.strip()
    if _URL.match(s):
        return "url"
    if _EMAIL.match(s):
        return "email_like"
    if _NUM.match(s):
        return "number"
    return "text_short" if len(text) < 80 else "text_long"


def _default_pasteboard():
    from AppKit import NSPasteboard
    return NSPasteboard.generalPasteboard()


def _default_frontmost() -> str | None:
    from AppKit import NSWorkspace
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return str(app.localizedName()) if app is not None else None


class ClipCollector:
    name = "clip"

    def __init__(self, tok, pasteboard=None, frontmost=None, **opts):
        self.tok = tok
        self._pb = pasteboard
        self._front = frontmost or _default_frontmost
        self._last = None
        self.last_error = None

    def _hash_and_kind(self, pb):
        types = [str(t) for t in (pb.types() or [])]
        for t in _FILE_TYPES:
            if t in types:
                data = pb.dataForType_(t)
                return self._h(bytes(data) if data is not None else b""), "file"
        for t in _IMG_TYPES:
            if t in types:
                data = pb.dataForType_(t)
                return self._h(bytes(data) if data is not None else b""), "image"
        for t in _TEXT_TYPES:
            if t in types:
                text = pb.stringForType_(t)
                if text is None:
                    break
                text = str(text)
                kind = classify_text(text)
                return self._h(text.encode("utf-8", "replace")), kind
        if types:
            data = pb.dataForType_(types[0])
            return self._h(bytes(data) if data is not None else b""), "other"
        return None, None

    @staticmethod
    def _h(b: bytes) -> str:
        return hashlib.sha256(b[:_MAX_BYTES]).hexdigest()

    def poll(self, now: float) -> list[Event]:
        try:
            if killswitch.is_killed(paths.flags_dir()):
                return []
            if self._pb is None:
                self._pb = _default_pasteboard()
            count = int(self._pb.changeCount())
            if self._last is None:
                self._last = count
                self.last_error = None
                return []
            if count == self._last:
                return []
            self._last = count
            digest, kind = self._hash_and_kind(self._pb)
            if digest is None:
                return []
            app = self._front() or "unknown"
            self.last_error = None
            return [Event(
                t=now,
                app=self.tok.tok("app", app),
                action="COPY",
                source=self.name,
                value=self.tok.tok("clip_hash", digest),
                shape=self.tok.tok("clip_shape", kind),
            )]
        except Exception:
            self.last_error = "clip_error"
            return []
