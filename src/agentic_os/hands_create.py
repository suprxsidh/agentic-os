"""Hands tool project_create: one deterministic step from an idea to a new hobby project.

The model only picks the tool and gives `name` and `idea`. Code makes the folder, the git repo, the
brain note, the manager entry, kai.md and next.md. No model call, no match on his words.
Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

from .config import brain_root
from .hands_store import ArgError, HandsError

ROOT_DIR = "coding-projects"          # inside an allowed build root (dispatch.ALLOWED_PROJECT_ROOTS)
MAX_SLUG = 40
MAX_NAME = 60
MAX_IDEA = 600
GLANCE_WORDS = 50
# Names that are work or never-push projects. A slug with one of these words inside is refused too.
RESERVED = {"videosearch", "eagle-eye", "eagle-eye-networks", "blue-ocean", "een", "yt-automator",
            "yt-automator-2-0", "boredroom", "intern-projects"}
RESERVED_PARTS = ("videosearch", "eagle-eye", "blue-ocean", "yt-automator", "boredroom")
RESERVED_WORDS = {"een", "eagle"}
FIRST_ITEM = "Build the first working version of the idea"
GITIGNORE = ".DS_Store\nnode_modules\n.venv\n__pycache__\n"


def _text(key: str, value, limit: int) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ArgError(f"project_create: arg {key!r} must be plain non-empty text")
    if len(text) > limit:
        raise ArgError(f"project_create: arg {key!r} is too long, give at most {limit} characters")
    return text


def make_slug(name: str) -> str:
    if "/" in name or "\\" in name or ".." in name or name.startswith("~"):
        raise ArgError("project_create: name must be a plain name, not a path")
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:MAX_SLUG].strip("-")
    if len(slug) < 2:
        raise ArgError("project_create: name needs at least 2 letters or digits")
    return slug


def _reserved(slug: str) -> bool:
    return (slug in RESERVED or any(p in slug for p in RESERVED_PARTS)
            or bool(RESERVED_WORDS & set(slug.split("-"))))


def _taken(brain: Path, slug: str) -> str:
    """Where this slug already lives, else ''."""
    from . import dispatch, managers, project_files as pf
    home = Path.home()
    for root in dispatch.ALLOWED_PROJECT_ROOTS:
        if (home / root / slug).exists():
            return f"a folder ~/{root}/{slug}"
    if (brain / "projects" / f"{slug}.md").exists() or (brain / "projects" / "_archive" / f"{slug}.md").exists():
        return "a brain note"
    if managers._path(brain, slug).exists() or (pf.projects_dir(brain) / slug).exists():
        return "a project file"
    try:
        known = {Path(p).name.lower() for p in managers.project_paths(brain).values()}
        from . import hands_tools
        known |= {hands_tools._norm(k) for k in hands_tools.project_folders()}
    except OSError:
        known = set()
    return "a known project" if slug in known else ""


def _git_identity() -> tuple[str, str]:
    out = []
    for key in ("user.name", "user.email"):
        try:
            r = subprocess.run(["git", "config", "--global", "--get", key], capture_output=True,
                               text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            r = None
        out.append(r.stdout.strip() if r is not None and r.returncode == 0 else "")
    if not all(out):
        raise HandsError("I cannot create a project: git has no name or email set. "
                         "Set them once with git config --global.")
    return out[0], out[1]


def _git(folder: Path, *args: str) -> None:
    r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise HandsError(f"I cannot create the git repo: git {args[0]} failed.")


def _sentences(idea: str, count: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", idea)
    return " ".join(parts[:count])


def _glance(idea: str) -> str:
    words = _sentences(idea).split()
    return " ".join(words[:GLANCE_WORDS])


def _repo_files(name: str, slug: str, idea: str) -> dict[str, str]:
    claude = (f"# {name}\n\n{_glance(idea)}\n\n"
              "Run the tests: add the command here when the first tests exist.\n\n"
              "Rules:\n- Work in small blocks. Write the test first.\n- Never push. This repo has no remote.\n"
              "- Never touch files outside this folder.\n"
              "- At the end of each block, update kai.md and next.md in ~/brain/kai/projects/"
              f"{slug}/.\n")
    return {"README.md": f"# {name}\n\n{idea}\n", "CLAUDE.md": claude,
            "future_plans.md": "# Future plans\n\n", ".gitignore": GITIGNORE}


def _note(name: str, slug: str, idea: str, today: date) -> str:
    return (f"# {name}\n\n**Path:** ~/{ROOT_DIR}/{slug}\n"
            f"Kind: hobby. Local-only: git repo, no remote, never pushed. Created {today.isoformat()}.\n"
            f"{_sentences(idea)}\n\n## Current state\n- Just created, nothing built yet.\n\n"
            f"Blocked on: nothing known. Next 3: {FIRST_ITEM.lower()}.\n")


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def project_create(args: dict) -> str:
    from . import dispatch, managers, project_files as pf, record, release
    from .hands_brain import NOW

    name = _text("name", args.get("name"), MAX_NAME)
    idea = _text("idea", args.get("idea"), MAX_IDEA)
    slug = make_slug(name)
    if _reserved(slug):
        raise ArgError(f"project_create: {slug!r} is a reserved or work name, pick another name")
    brain, today = brain_root(), NOW().date()
    if why := _taken(brain, slug):
        raise ArgError(f"project_create: {slug} already exists as {why}, pick another name")
    folder = Path.home() / ROOT_DIR / slug
    if not dispatch.is_allowed_project_path(folder) or release._skip_path(slug, str(folder)):
        raise HandsError(f"I cannot create {slug}: the folder is outside the places I may build in.")
    user, email = _git_identity()

    made_folder = False
    ctx = record.Ctx(brain, today)
    try:
        folder.mkdir(parents=True)
        made_folder = True
        for fname, text in _repo_files(name, slug, idea).items():
            (folder / fname).write_text(text, encoding="utf-8")
        _git(folder, "init", "-q", "-b", "main")
        _git(folder, "config", "user.name", user)
        _git(folder, "config", "user.email", email)
        _git(folder, "config", "commit.gpgsign", "false")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", f"init: {name}")

        def new_file(p: Path, text: str | None = None) -> None:
            ctx.before[p] = None
            if text is not None:
                ctx.write(p, text)
            ctx.add("file_create", p, "file", None, _sha(p.read_text(encoding="utf-8")))

        new_file(brain / "projects" / f"{slug}.md", _note(name, slug, idea, today))
        managers.seed(brain, today)
        new_file(managers._path(brain, slug))
        kai = pf.render_kai(today, name=name, slug=slug, kind="hobby", visibility="private", path=str(folder),
                            glance=_glance(idea), now=["Just created, nothing built yet."],
                            blocked="nothing known", writer="code")
        nxt = pf.render_next(slug, today, [(FIRST_ITEM, "M")], writer="code")
        ctx.before[pf.file_path(brain, slug, "kai.md")] = None
        new_file(pf.write_kai(brain, slug, kai))
        ctx.before[pf.file_path(brain, slug, "next.md")] = None
        new_file(pf.write_next(brain, slug, nxt))
        record.log_changes(brain, ctx, "create", slug, f"project_create {name}", "hands")
    except (OSError, subprocess.SubprocessError, pf.ProjectFileError, ValueError, HandsError) as exc:
        if made_folder:
            shutil.rmtree(folder, ignore_errors=True)
        for p in ctx.before:
            p.unlink(missing_ok=True)
        if isinstance(exc, HandsError):
            raise
        raise HandsError(f"I cannot create {slug}: {type(exc).__name__}.") from None
    return (f"Created {slug}. Say what to build first.\n"
            f"Folder: {folder}\n"
            "Made: local git repo on main with one commit (no remote, never pushed), README, CLAUDE.md, "
            "future_plans.md, brain note, status files, band active.\n"
            "Undo removes the brain files only; the folder stays.")
