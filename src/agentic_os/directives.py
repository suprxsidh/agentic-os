# src/agentic_os/directives.py
"""Durable directives: standing corrections/preferences ("from now on...",
"always...", "stop doing...") that must never roll off Kai's context the way
the 3-day rolling journal does. Stored at ``~/brain/kai/directives.md``,
plain markdown, always loaded whole into the system prompt (see chat.py) —
small by design, this is a short list of rules, not a log.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

_PATH_PARTS = ("kai", "directives.md")
_HEADER = "# Durable directives (always applied, never expire)\n\n"
_NONE_TEXT = "(none yet)"


def _path(brain_root: Path) -> Path:
    return brain_root / _PATH_PARTS[0] / _PATH_PARTS[1]


def read_directives(brain_root: Path) -> list[str]:
    """Every "- ..." bullet line's text, in file order. Missing file -> []."""
    path = _path(brain_root)
    if not path.exists():
        return []
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("- "):
            out.append(line[2:].strip())
    return out


def load_directives_text(brain_root: Path) -> str:
    """Rendered block for the system prompt: bullet list, or a plain
    "(none yet)" placeholder so the template never has an empty gap."""
    directives = read_directives(brain_root)
    if not directives:
        return _NONE_TEXT
    return "\n".join(f"- {d}" for d in directives)


def append_directive(brain_root: Path, text: str, *, when: date | None = None) -> str:
    """Append one durable directive, creating the file (with header) if
    needed. Returns the stripped text actually stored."""
    clean = text.strip()
    path = _path(brain_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(_HEADER)
    day = when or date.today()
    with path.open("a") as f:
        f.write(f"- {clean} (added {day.isoformat()})\n")
    return clean
