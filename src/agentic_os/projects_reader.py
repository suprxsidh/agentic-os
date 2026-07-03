from __future__ import annotations

import re
from pathlib import Path

_SECTION_RE = re.compile(r"^## Next 3 actions\s*$", re.M)
_HEADING_RE = re.compile(r"^#{1,6}\s", re.M)
_ITEM_RE = re.compile(r"^\d+\.\s*(.+)$")
_PLACEHOLDER = "(update from latest session)"


def _extract_next_actions(text: str) -> list[str]:
    m = _SECTION_RE.search(text)
    if not m:
        return []

    rest = text[m.end() :]
    next_heading = _HEADING_RE.search(rest)
    section = rest[: next_heading.start()] if next_heading else rest

    items = []
    for line in section.splitlines():
        im = _ITEM_RE.match(line.strip())
        if im and im.group(1).strip() and im.group(1).strip() != _PLACEHOLDER:
            items.append(im.group(1).strip())

    return items


def read_next_actions(brain_root: Path) -> list[tuple[str, list[str]]]:
    projects_dir = brain_root / "projects"
    if not projects_dir.exists():
        return []

    out = []
    for p in sorted(projects_dir.glob("*.md")):
        actions = _extract_next_actions(p.read_text())
        if actions:
            out.append((p.stem, actions))

    return out
