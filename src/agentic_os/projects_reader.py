from __future__ import annotations

import re
from pathlib import Path

_SECTION_RE = re.compile(r"^## Next 3 actions\s*$", re.M)
_HEADING_RE = re.compile(r"^#{1,6}\s", re.M)
_ITEM_RE = re.compile(r"^\d+\.\s*(.+)$")
_PLACEHOLDER = "(update from latest session)"


def _find_section_lines(lines: list[str]) -> tuple[int, int] | None:
    """Line-index bounds (start inclusive, end exclusive) of Next 3
    actions section body: start = line right after heading, end =
    next heading or len(lines) if isn't one. Shared by both read and
    write paths so they never disagree about list parsing."""
    start = None
    for i, line in enumerate(lines):
        if _SECTION_RE.match(line):
            start = i + 1
            break

    if start is None:
        return None

    end = len(lines)
    for i in range(start, len(lines)):
        if _HEADING_RE.match(lines[i]):
            end = i
            break

    return start, end


def _parse_items(lines: list[str], start: int, end: int) -> list[tuple[int, str]]:
    """(line_index, item_text) pairs from lines[start:end] that parse
    as numbered items with non-empty, non-placeholder text."""
    items = []
    for i in range(start, end):
        line = lines[i]
        m = _ITEM_RE.match(line.strip())
        if m:
            text = m.group(1).strip()
            if text and text != _PLACEHOLDER:
                items.append((i, text))
    return items


def _extract_next_actions(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    bounds = _find_section_lines(lines)
    if bounds is None:
        return []

    start, end = bounds
    items = _parse_items(lines, start, end)
    return [text for _, text in items]


def _extract_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip() or fallback
    return fallback


def read_next_actions(brain_root: Path) -> list[tuple[str, str, list[str]]]:
    """(stem, display_title, actions) per project. The stem is the canonical
    key (complete_next_action looks files up by it); the title is the file's
    H1 and is display-only."""
    projects_dir = brain_root / "projects"
    if not projects_dir.exists():
        return []

    out = []
    for p in sorted(projects_dir.glob("*.md")):
        text = p.read_text()
        actions = _extract_next_actions(text)
        if actions:
            out.append((p.stem, _extract_title(text, p.stem), actions))

    return out


def complete_next_action(brain_root: Path, project: str, index: int) -> str:
    """Remove 1-based `index`'th `project`'s Next 3 actions,
    renumber what's left, write file, return removed item's text.
    Raises ValueError on unknown project, missing section,
    or out-of-range index — all caught by chat.py's
    existing per-command error handling."""
    if project != Path(project).name:
        raise ValueError(f"invalid project name {project!r}")

    path = brain_root / "projects" / f"{project}.md"
    if not path.exists():
        raise ValueError(f"no project file for {project!r}")

    text = path.read_text()
    lines = text.splitlines(keepends=True)
    bounds = _find_section_lines(lines)
    if bounds is None:
        raise ValueError(f"{project!r} no '## Next 3 actions' section")

    start, end = bounds
    item_lines = _parse_items(lines, start, end)

    if not (1 <= index <= len(item_lines)):
        raise ValueError(
            f"index {index} out of range for {project!r} "
            f"(has {len(item_lines)} next action(s))"
        )

    removed_index, removed_text = item_lines[index - 1]
    keep_texts = [text_ for i, text_ in item_lines if i != removed_index]

    if keep_texts:
        new_body = [f"{n}. {t}\n" for n, t in enumerate(keep_texts, start=1)]
    else:
        new_body = [f"1. {_PLACEHOLDER}\n"]

    trailing_blank_count = 0
    i = end - 1
    while i >= start and lines[i].strip() == "":
        trailing_blank_count += 1
        i -= 1
    trailing_blanks = lines[end - trailing_blank_count : end] if trailing_blank_count else []

    new_lines = lines[:start] + new_body + trailing_blanks + lines[end:]
    path.write_text("".join(new_lines))

    return removed_text
