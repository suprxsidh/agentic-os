from __future__ import annotations

from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .loops import read_loops
from .plate import build_plate, render_plate
from .spheres import SPHERES, read_sphere_map, sphere_for_calendar, sphere_for_task_category, sphere_for_text

_MAX_GREP_HITS = 20
_MIN_KEYWORD_LEN = 4
_JOURNAL_FILES = 3
_JOURNAL_CHAR_CAP = 2500


def _sphere_section(header: str, grouped: dict[str, list[str]]) -> str:
    """Renders a header + one "### Sphere" sub-block per non-empty sphere,
    in SPHERES order. "" (nothing appended) when every sphere is empty —
    keeps this a strict superset of the old flat-blob behavior: the section
    only ever appears when it would have appeared before."""
    blocks = [
        f"### {sphere.capitalize()}\n" + "\n".join(grouped[sphere])
        for sphere in SPHERES
        if grouped.get(sphere)
    ]
    if not blocks:
        return ""
    return f"\n{header}\n" + "\n".join(blocks)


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
    sphere_map = read_sphere_map(brain_root)

    open_tasks = store.list(include_done=False)
    if open_tasks:
        grouped: dict[str, list[str]] = {s: [] for s in SPHERES}
        for cat, _idx, task in open_tasks:
            due_str = f" due {task.due.isoformat()}" if task.due else ""
            grouped[sphere_for_task_category(cat)].append(f"- {task.text} ({cat}){due_str}")
        section = _sphere_section("Tasks by sphere:", grouped)
        if section:
            parts.append(section)

    if upcoming:
        grouped = {s: [] for s in SPHERES}
        for e in sorted(upcoming, key=lambda e: e.start):
            line = f"- {e.start:%Y-%m-%d %a %H:%M}-{e.end:%H:%M} {e.title} ({e.calendar_name})"
            grouped[sphere_for_calendar(sphere_map, e.calendar_name)].append(line)
        section = _sphere_section(
            "Upcoming events (editable by calendar actions):", grouped
        )
        if section:
            parts.append(section)

    open_loops = [l for l in read_loops(brain_root) if l.status == "open"]
    if open_loops:
        grouped = {s: [] for s in SPHERES}
        for l in open_loops:
            grouped[sphere_for_text(f"{l.key} {l.text}")].append(f"- {l.key}: {l.text}")
        section = _sphere_section("Open loops (mute via mute_loop):", grouped)
        if section:
            parts.append(section)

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
        if (
            rel == Path("kai") / "loops.md"
            or rel.parts[:2] == ("kai", "journal")
            or rel.parts[:2] == ("kai", "sessions")
        ):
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
