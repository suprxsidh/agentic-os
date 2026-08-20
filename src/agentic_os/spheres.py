# src/agentic_os/spheres.py
"""Sphere mapping: groups calendar accounts (and, heuristically, loop/task
text) into work / university / personal "spheres" so Kai can answer status
questions scoped to one life area instead of one flat blob.

Mapping lives in ``~/brain/kai/spheres.md`` — human-editable, human-readable,
same portability rule as the rest of Kai's mind (see CLAUDE.md: "Kai's mind
must stay portable"). Missing or malformed lines never raise; this file is
meant to be hand-edited and is allowed to be imperfect — see the seeded
comment at its top for the "initial guess, please correct" framing.
"""

from __future__ import annotations

import re
from pathlib import Path

SPHERES: tuple[str, ...] = ("work", "university", "personal")
DEFAULT_SPHERE = "personal"

_PATH_PARTS = ("kai", "spheres.md")
_LINE_RE = re.compile(r"^(work|university|personal)\s*:\s*(.*)$", re.IGNORECASE)

# Keyword heuristic used when spheres.md has no explicit mapping for a given
# calendar name, or for free-form text (loop key/text) that was never going
# to have an explicit mapping in the first place. Best-guess only — wrong
# guesses just land things in "personal", never crash, never block.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "work": ("work", "een", "eagle eye"),
    "university": (
        "university", "college", "iitm", "smail", "masters", "course",
        "class", "semester", "academic",
    ),
}

# Existing BrainStore task categories (personal/work/freelance) map onto the
# three spheres explicitly: freelance is paid client work, closer to "work"
# than "personal" for status-answer grouping purposes.
_TASK_CATEGORY_SPHERE: dict[str, str] = {
    "work": "work",
    "freelance": "work",
    "personal": "personal",
}


def _path(brain_root: Path) -> Path:
    return brain_root / _PATH_PARTS[0] / _PATH_PARTS[1]


def read_sphere_map(brain_root: Path) -> dict[str, list[str]]:
    """Parse "sphere: name, name" lines from spheres.md into a dict of
    sphere -> list of exact calendar/account names. Missing file, missing
    dir, or a line that doesn't parse just contributes nothing — never
    raises."""
    mapping: dict[str, list[str]] = {s: [] for s in SPHERES}
    path = _path(brain_root)
    if not path.exists():
        return mapping
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return mapping
    for line in text.splitlines():
        m = _LINE_RE.match(line.strip())
        if not m:
            continue
        sphere = m.group(1).lower()
        # Strip parenthetical asides ("(none found yet)", "Suprasidh
        # (primary), other") wholesale before splitting on commas — a
        # human-edited placeholder note must never leak comma-separated
        # prose fragments into the real mapping.
        value = re.sub(r"\([^)]*\)", "", m.group(2))
        for name in value.split(","):
            name = name.strip()
            if name:
                mapping[sphere].append(name)
    return mapping


def sphere_for_calendar(mapping: dict[str, list[str]], calendar_name: str) -> str:
    """Exact (case-insensitive) match against spheres.md's mapping first;
    falls back to the keyword heuristic, then to "personal" — never raises,
    never returns anything outside SPHERES."""
    needle = (calendar_name or "").strip().lower()
    for sphere, names in mapping.items():
        for name in names:
            if name.strip().lower() == needle:
                return sphere
    return sphere_for_text(calendar_name)


def sphere_for_text(text: str) -> str:
    """Best-guess keyword heuristic for things with no explicit mapping
    (loop text, calendar names spheres.md doesn't cover) — never
    authoritative, just a grouping/sort key. Wrong guesses land in
    "personal", the default bucket.

    Matches on word boundaries, not bare substrings — "work" must not fire
    on "coursework"."""
    lower = (text or "").lower()
    for sphere, words in _KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", lower) for w in words):
            return sphere
    return DEFAULT_SPHERE


def sphere_for_task_category(category: str) -> str:
    return _TASK_CATEGORY_SPHERE.get((category or "").strip().lower(), DEFAULT_SPHERE)
