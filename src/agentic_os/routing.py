"""Pure input router for the panel. Chat is the default; capture requires
explicit grammar (see parser.looks_like_capture). No AppKit imports here."""
from __future__ import annotations

from .parser import looks_like_capture


def route_input(raw: str, pending_count: int) -> tuple[str, str]:
    """Returns (kind, payload).

    kind: "noop" | "plate" | "confirm" | "confirm_ambiguous" | "capture" | "chat"
    """
    text = raw.strip()
    if not text:
        return ("noop", "")
    if text == "/plate":
        return ("plate", "")
    if text.lower() in ("yes", "ok") and pending_count:
        return ("confirm", "") if pending_count == 1 else ("confirm_ambiguous", "")
    if text.startswith("?"):
        question = text[1:].strip()
        return ("chat", question) if question else ("noop", "")
    if looks_like_capture(text):
        return ("capture", text)
    return ("chat", text)
