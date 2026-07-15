from __future__ import annotations

from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .loops import read_loops
from .plate import build_plate, render_plate

_MAX_GREP_HITS = 20
_MIN_KEYWORD_LEN = 4
_JOURNAL_FILES = 3
_JOURNAL_CHAR_CAP = 2500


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

    journal = _recent_journal(brain_root)
    if journal:
        parts.append("\nRecent journal (Kai's episodic memory):\n" + journal)

    keywords = {
        s for w in message.split() if len(s := w.strip(".,!?\"'").lower()) >= _MIN_KEYWORD_LEN
    }
    if keywords:
        hits = _grep_brain(brain_root, keywords)
        if hits:
            parts.append("\nRelevant notes:\n" + hits)
    return "".join(parts)


def _recent_journal(brain_root: Path) -> str:
    journal_dir = brain_root / "kai" / "journal"
    if not journal_dir.is_dir():
        return ""
    chunks: list[str] = []
    total = 0
    # newest first so the cap always sacrifices older days, then restore order.
    # `if chunks and ...` guarantees the newest file is always included even
    # when it alone exceeds the cap — an oversized day must not blank the section.
    for path in sorted(journal_dir.glob("*.md"))[-_JOURNAL_FILES:][::-1]:
        try:
            text = path.read_text(errors="replace").strip()
        except OSError:
            continue
        if chunks and total + len(text) > _JOURNAL_CHAR_CAP:
            break
        chunks.append(text)
        total += len(text)
    return "\n\n".join(reversed(chunks))


def _grep_brain(brain_root: Path, keywords: set[str]) -> str:
    hits: list[str] = []
    for path in sorted(brain_root.rglob("*.md")):
        if ".git" in path.parts:
            continue
        rel = path.relative_to(brain_root)
        if rel == Path("kai") / "loops.md" or rel.parts[:2] == ("kai", "journal"):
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
