"""Kai project files: ~/brain/kai/projects/<slug>/kai.md and next.md.

Templates, safe read/write, validator and the check behind `agentic project-files check`.
No model calls. Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md.
The band (active/cooling/stale) is not here; it stays in kai/managers/.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

KAI_MAX_WORDS = 150        # glance + now + blocked body text
GLANCE_MAX_WORDS = 60
NOW_MAX_BULLETS = 3
NOW_MAX_WORDS = 20         # per bullet
BLOCKED_MAX_WORDS = 30
NEXT_MAX_OPEN = 10
NEXT_MAX_LINES = 40        # open + done
KAI_MAX_BYTES = 4096
NEXT_MAX_BYTES = 4096

KINDS = ("hobby", "freelance", "work", "folder", "setup")
VISIBILITIES = ("public", "private", "local-only")
SIZES = ("S", "M", "L")

# File mode follows the existing brain files (managers/, about/): 0644.
FILE_MODE = 0o644

_SLUG = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_UPDATED = re.compile(r"^(\d{4}-\d{2}-\d{2}) ([a-z][a-z-]*)$")
_ITEM = re.compile(r"^- \[( |x)\] (\S.*?) \| size ([A-Z]+) \| added (\d{4}-\d{2}-\d{2})$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

KAI_TEMPLATE = """# {name}
slug: {slug}
kind: {kind}
visibility: {visibility}
path: {path}
updated: {date} {writer}
## At a glance
{glance}
## Now
{now}
## Blocked on
{blocked}
"""

NEXT_TEMPLATE = """# Next steps: {slug}
updated: {date} {writer}
{items}"""


class ProjectFileError(ValueError):
    """Bad slug, oversize file, or a write that would break a rule."""


@dataclass(frozen=True)
class Problem:
    file: str      # "kai.md" or "next.md"
    reason: str    # missing, unreadable, over_bytes, over_words, over_items, bad_header,
                   # bad_field, slug_mismatch, missing_section, bad_blocked, bad_item, bad_updated
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.file}: {self.reason}" + (f" ({self.detail})" if self.detail else "")


LIMIT_REASONS = {"over_bytes", "over_words", "over_items"}


@dataclass
class Row:
    slug: str
    status: str                      # valid | missing | invalid | over-limit
    problems: list[Problem] = field(default_factory=list)
    folder: str = ""


# ---- paths and safe IO ----

def check_slug(slug: str) -> str:
    if not isinstance(slug, str) or not _SLUG.match(slug) or ".." in slug:
        raise ProjectFileError(f"bad slug: {slug!r}")
    return slug


def projects_dir(brain_root: Path) -> Path:
    return Path(brain_root) / "kai" / "projects"


def file_path(brain_root: Path, slug: str, name: str) -> Path:
    return projects_dir(brain_root) / check_slug(slug) / name


def resolve_folder(brain_root: Path, slug: str) -> str:
    """The project's real repo folder, or ''. Reuses room_router.project_folder (same as builds)."""
    from . import room_router

    return room_router.project_folder(Path(brain_root), slug)


def _read(brain_root: Path, slug: str, name: str, cap: int) -> str | None:
    p = file_path(brain_root, slug, name)
    try:
        size = p.stat().st_size
    except FileNotFoundError:
        return None
    if size > cap:
        raise ProjectFileError(f"{name} is {size} bytes, over the {cap} byte cap")
    try:
        return p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def read_kai(brain_root: Path, slug: str) -> str | None:
    """Text of kai.md, None if missing. Raises ProjectFileError if over the byte cap."""
    return _read(brain_root, slug, "kai.md", KAI_MAX_BYTES)


def read_next(brain_root: Path, slug: str) -> str | None:
    return _read(brain_root, slug, "next.md", NEXT_MAX_BYTES)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-pf-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, FILE_MODE)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write(brain_root: Path, slug: str, name: str, text: str, problems: list[Problem]) -> Path:
    if problems:
        raise ProjectFileError("; ".join(str(p) for p in problems))
    p = file_path(brain_root, slug, name)
    _atomic_write(p, text)
    return p


def write_kai(brain_root: Path, slug: str, text: str) -> Path:
    """Validate, then atomic write. Invalid text raises and leaves the old file."""
    return _write(brain_root, slug, "kai.md", text, validate_kai(text, slug))


def write_next(brain_root: Path, slug: str, text: str) -> Path:
    return _write(brain_root, slug, "next.md", text, validate_next(text, slug))


# ---- templates ----

def _one(s: str) -> str:
    return " ".join(str(s).split())


def render_kai(today: date, *, name: str, slug: str, kind: str, visibility: str, path: str,
               glance: str, now: list[str], blocked: str, writer: str = "refresher") -> str:
    return KAI_TEMPLATE.format(
        name=_one(name), slug=slug, kind=kind, visibility=visibility, path=_one(path) or "none",
        date=today.isoformat(), writer=writer, glance=_one(glance),
        now="\n".join(f"- {_one(b)}" for b in now), blocked=_one(blocked) or "nothing")


def render_next(slug: str, today: date, items: list[tuple], writer: str = "refresher") -> str:
    """items: (text, size) or (text, size, added_date); all written as open."""
    lines = []
    for it in items:
        text, size = it[0], it[1]
        added = it[2] if len(it) > 2 else today
        lines.append(f"- [ ] {_one(text)} | size {size} | added {added.isoformat()}\n")
    return NEXT_TEMPLATE.format(slug=slug, date=today.isoformat(), writer=writer,
                                items="".join(lines))


# ---- validation ----

def _words(s: str) -> int:
    return len(s.split())


def _sections(lines: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    cur = None
    for ln in lines:
        if ln.startswith("## "):
            cur = ln[3:].strip()
            out[cur] = []
        elif cur is not None:
            out[cur].append(ln)
    return out


def _parse_kai(text: str):
    lines = text.splitlines()
    head, rest = {}, []
    for i, ln in enumerate(lines):
        if ln.startswith("## "):
            rest = lines[i:]
            break
        if i and ":" in ln:
            k, v = ln.split(":", 1)
            head[k.strip()] = v.strip()
    return lines, head, _sections(rest)


def body_words(text: str) -> int:
    """Words in the three body sections (headings and header fields not counted)."""
    _, _, sec = _parse_kai(text)
    return sum(_words(re.sub(r"^- ", "", ln)) for k in ("At a glance", "Now", "Blocked on")
               for ln in sec.get(k, []))


def validate_kai(text: str, slug: str) -> list[Problem]:
    f = "kai.md"
    if len(text.encode("utf-8")) > KAI_MAX_BYTES:
        return [Problem(f, "over_bytes", f"max {KAI_MAX_BYTES}")]
    P: list[Problem] = []
    lines, head, sec = _parse_kai(text)
    if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
        P.append(Problem(f, "bad_header", "first line must be '# <Name>'"))
    for key in ("slug", "kind", "visibility", "path", "updated"):
        if not head.get(key):
            P.append(Problem(f, "bad_field", f"{key} missing"))
    if head.get("slug") and head["slug"] != slug:
        P.append(Problem(f, "slug_mismatch", f"{head['slug']} != {slug}"))
    if head.get("kind") and head["kind"] not in KINDS:
        P.append(Problem(f, "bad_field", f"kind {head['kind']}"))
    if head.get("visibility") and head["visibility"] not in VISIBILITIES:
        P.append(Problem(f, "bad_field", f"visibility {head['visibility']}"))
    if head.get("updated") and not _UPDATED.match(head["updated"]):
        P.append(Problem(f, "bad_updated", head["updated"]))
    for s in ("At a glance", "Now", "Blocked on"):
        if s not in sec:
            P.append(Problem(f, "missing_section", s))
    if P:
        return P
    glance = " ".join(sec["At a glance"]).strip()
    if not glance:
        P.append(Problem(f, "missing_section", "At a glance is empty"))
    elif _words(glance) > GLANCE_MAX_WORDS:
        P.append(Problem(f, "over_words", f"At a glance {_words(glance)} > {GLANCE_MAX_WORDS}"))
    bullets = [b for b in sec["Now"] if b.strip()]
    if not bullets or any(not b.startswith("- ") for b in bullets):
        P.append(Problem(f, "bad_item", "Now needs '- ' bullets"))
    else:
        if len(bullets) > NOW_MAX_BULLETS:
            P.append(Problem(f, "over_items", f"Now {len(bullets)} > {NOW_MAX_BULLETS}"))
        for b in bullets:
            if _words(b[2:]) > NOW_MAX_WORDS:
                P.append(Problem(f, "over_words", f"Now bullet {_words(b[2:])} > {NOW_MAX_WORDS}"))
                break
    blocked = [b for b in sec["Blocked on"] if b.strip()]
    if len(blocked) != 1:
        P.append(Problem(f, "bad_blocked", f"{len(blocked)} lines, need 1"))
    elif _words(blocked[0]) > BLOCKED_MAX_WORDS:
        P.append(Problem(f, "over_words", f"Blocked on {_words(blocked[0])} > {BLOCKED_MAX_WORDS}"))
    if not P and body_words(text) > KAI_MAX_WORDS:
        P.append(Problem(f, "over_words", f"body {body_words(text)} > {KAI_MAX_WORDS}"))
    return P


def validate_next(text: str, slug: str) -> list[Problem]:
    f = "next.md"
    if len(text.encode("utf-8")) > NEXT_MAX_BYTES:
        return [Problem(f, "over_bytes", f"max {NEXT_MAX_BYTES}")]
    P: list[Problem] = []
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2 or not lines[0].startswith("# Next steps: "):
        return [Problem(f, "bad_header", "first line must be '# Next steps: <slug>'")]
    if lines[0][len("# Next steps: "):].strip() != slug:
        P.append(Problem(f, "slug_mismatch", lines[0]))
    m = re.match(r"^updated: (.+)$", lines[1])
    if not m or not _UPDATED.match(m.group(1)):
        P.append(Problem(f, "bad_updated", lines[1]))
    items = lines[2:]
    open_n = 0
    for ln in items:
        mi = _ITEM.match(ln)
        if not mi or mi.group(3) not in SIZES:
            P.append(Problem(f, "bad_item", ln[:60]))
            continue
        open_n += mi.group(1) == " "
    if P:
        return P
    if open_n > NEXT_MAX_OPEN:
        P.append(Problem(f, "over_items", f"{open_n} open > {NEXT_MAX_OPEN}"))
    if len(items) > NEXT_MAX_LINES:
        P.append(Problem(f, "over_items", f"{len(items)} lines > {NEXT_MAX_LINES}"))
    return P


# ---- check ----

def known_slugs(brain_root: Path) -> list[str]:
    """Brain notes (brain/projects/*.md) plus any folder already in kai/projects."""
    root = Path(brain_root)
    s = {p.stem for p in (root / "projects").glob("*.md")}
    d = projects_dir(root)
    if d.is_dir():
        s |= {p.name for p in d.iterdir() if p.is_dir()}
    return sorted(x for x in s if _SLUG.match(x))


def _check_file(brain_root, slug, name, cap, validator) -> list[Problem]:
    try:
        text = _read(brain_root, slug, name, cap)
    except ProjectFileError as e:
        return [Problem(name, "over_bytes", str(e))]
    except (OSError, UnicodeDecodeError) as e:
        return [Problem(name, "unreadable", type(e).__name__)]
    if text is None:
        return [Problem(name, "missing")]
    return validator(text, slug)


def check_one(brain_root: Path, slug: str) -> Row:
    probs = (_check_file(brain_root, slug, "kai.md", KAI_MAX_BYTES, validate_kai)
             + _check_file(brain_root, slug, "next.md", NEXT_MAX_BYTES, validate_next))
    real = [p for p in probs if p.reason != "missing"]
    if any(p.reason not in LIMIT_REASONS for p in real):
        status = "invalid"
    elif real:
        status = "over-limit"
    elif probs:
        status = "missing"
    else:
        status = "valid"
    try:
        folder = resolve_folder(brain_root, slug)
    except Exception:
        folder = ""
    return Row(slug, status, probs, folder)


def check_projects(brain_root: Path, slug: str | None = None) -> list[Row]:
    slugs = [check_slug(slug)] if slug else known_slugs(brain_root)
    return [check_one(Path(brain_root), s) for s in slugs]


def summarize(rows: list[Row]) -> dict:
    counts = {"valid": 0, "missing": 0, "invalid": 0, "over-limit": 0}
    for r in rows:
        counts[r.status] += 1
    return counts
