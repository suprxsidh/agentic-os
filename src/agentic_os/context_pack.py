from __future__ import annotations

from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .loops import read_loops
from .plate import build_plate, render_plate

_MAX_GREP_HITS = 20
_MIN_KEYWORD_LEN = 4


def build_context_pack(
    store: BrainStore,
    brain_root: Path,
    events: list[CalendarEvent],
    today: date,
    message: str,
    upcoming: list[CalendarEvent] | None = None,
) -> str:
    plate = build_plate(store, brain_root, events, today)
    parts = [render_plate(plate, today)]

    if upcoming:
        lines = [
            f"- {e.start:%Y-%m-%d %a %H:%M}-{e.end:%H:%M} {e.title} ({e.calendar_name})"
            for e in sorted(upcoming, key=lambda e: e.start)
        ]
        parts.append("\nUpcoming events (editable by calendar actions):\n" + "\n".join(lines))

    open_loops = [l for l in read_loops(brain_root) if l.status == "open"]
    if open_loops:
        parts.append(
            "\nOpen loops (mute via mute_loop):\n"
            + "\n".join(f"- {l.key}: {l.text}" for l in open_loops)
        )

    keywords = {
        s for w in message.split() if len(s := w.strip(".,!?\"'").lower()) >= _MIN_KEYWORD_LEN
    }
    if keywords:
        hits = _grep_brain(brain_root, keywords)
        if hits:
            parts.append("\nRelevant notes:\n" + hits)
    return "".join(parts)


def _grep_brain(brain_root: Path, keywords: set[str]) -> str:
    hits: list[str] = []
    for path in sorted(brain_root.rglob("*.md")):
        if ".git" in path.parts:
            continue
        if path.relative_to(brain_root) == Path("kai") / "loops.md":
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            lower = line.lower()
            if any(k in lower for k in keywords):
                hits.append(f"{path.relative_to(brain_root)}: {line.strip()}")
                if len(hits) >= _MAX_GREP_HITS:
                    return "\n".join(hits)
    return "\n".join(hits)
