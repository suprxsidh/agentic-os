from __future__ import annotations

import re
from datetime import date
from pathlib import Path

_SECTION_RE = re.compile(r"^## Next 3 actions\s*$", re.M)
_NOTES_SECTION_RE = re.compile(r"^## Notes\s*$", re.M)
_HEADING_RE = re.compile(r"^#{1,6}\s", re.M)
_ITEM_RE = re.compile(r"^\d+\.\s*(.+)$")
_PLACEHOLDER = "(update from latest session)"
_PATH_RE = re.compile(r"^\*\*Path:\*\*\s*(.+?)\s*$")
_NOTES_HEADING = "## Notes"


def _find_section_lines(
    lines: list[str], heading_re: re.Pattern[str] = _SECTION_RE
) -> tuple[int, int] | None:
    """Line-index bounds (start inclusive, end exclusive) of a heading's
    section body: start = line right after the heading, end = next heading
    or len(lines) if there isn't one. Shared by every read/write path that
    needs one project-file section so they never disagree about parsing.
    Defaults to the "## Next 3 actions" heading; pass another compiled
    heading regex (e.g. `_NOTES_SECTION_RE`) to locate a different section."""
    start = None
    for i, line in enumerate(lines):
        if heading_re.match(line):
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


def _validate_project_path(brain_root: Path, project: str) -> Path:
    """Shared existence/traversal guard for every project-file mutation —
    same validation `complete_next_action` already did inline, now reused
    by the resume/note/log verbs too."""
    if project != Path(project).name:
        raise ValueError(f"invalid project name {project!r}")
    path = brain_root / "projects" / f"{project}.md"
    if not path.exists():
        raise ValueError(f"no project file for {project!r}")
    return path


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
    path = _validate_project_path(brain_root, project)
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


def read_project_path(brain_root: Path, project: str) -> str | None:
    """The project's `**Path:** ...` line value (e.g. `~/agentic-os`), or
    None if the file has no such line. Raises ValueError on unknown project
    (same validation every other project-file verb uses)."""
    path = _validate_project_path(brain_root, project)
    for line in path.read_text().splitlines():
        m = _PATH_RE.match(line.strip())
        if m:
            return m.group(1).strip()
    return None


def project_summary(brain_root: Path, project: str) -> tuple[str, list[str]]:
    """(display_title, next_actions) for resuming a project — title always
    resolves (H1 or the project stem as fallback); next_actions is simply
    [] when the section is missing or empty (that alone never raises;
    only an unknown project does)."""
    path = _validate_project_path(brain_root, project)
    text = path.read_text()
    return _extract_title(text, project), _extract_next_actions(text)


def append_project_note(
    brain_root: Path, project: str, note: str, *, when: date | None = None
) -> str:
    """Route a note to a specific project file instead of the flat brain
    inbox. Appends inside an existing '## Notes' section if there is one,
    otherwise creates one at the end of the file. Returns the stored
    (stripped) note text."""
    path = _validate_project_path(brain_root, project)
    clean = note.strip()
    if not clean:
        raise ValueError("append_project_note needs non-empty text")
    day = when or date.today()
    entry = f"- {clean} (added {day.isoformat()})\n"

    text = path.read_text()
    lines = text.splitlines(keepends=True)
    bounds = _find_section_lines(lines, _NOTES_SECTION_RE)
    if bounds is None:
        if text and not text.endswith("\n"):
            text += "\n"
        if text and not text.endswith("\n\n"):
            text += "\n"
        text += f"{_NOTES_HEADING}\n{entry}"
        path.write_text(text)
    else:
        start, end = bounds
        # insert right after the section's last real line, before any
        # trailing blank lines that separate it from the next heading —
        # otherwise every note lands after a growing gap instead of stacking
        insert_at = end
        while insert_at > start and lines[insert_at - 1].strip() == "":
            insert_at -= 1
        new_lines = lines[:insert_at] + [entry] + lines[insert_at:]
        path.write_text("".join(new_lines))
    return clean


def log_project(
    brain_root: Path, project: str, entry: str, *, when: date | None = None
) -> str:
    """Prepend a dated '**Update YYYY-MM-DD: ...**' paragraph — the
    running end-of-work-block log convention already used by hand in every
    project file, as a one-call action instead of fully manual editing.
    Lands right after the H1 (and the `**Path:**` line, if present) so the
    log stays newest-first, matching hand-written entries. Returns the
    stored (stripped) entry text."""
    path = _validate_project_path(brain_root, project)
    clean = entry.strip()
    if not clean:
        raise ValueError("log_project needs non-empty text")
    day = when or date.today()

    lines = path.read_text().splitlines(keepends=True)

    def _skip_blank(idx: int) -> int:
        while idx < len(lines) and lines[idx].strip() == "":
            idx += 1
        return idx

    insert_at = 0
    for i, line in enumerate(lines):
        if line.startswith("# "):
            insert_at = i + 1
            break
    insert_at = _skip_blank(insert_at)
    if insert_at < len(lines) and _PATH_RE.match(lines[insert_at].strip()):
        insert_at += 1
        insert_at = _skip_blank(insert_at)

    paragraph = f"**Update {day.isoformat()}: {clean}**\n\n"
    new_lines = lines[:insert_at] + [paragraph] + lines[insert_at:]
    path.write_text("".join(new_lines))
    return clean
