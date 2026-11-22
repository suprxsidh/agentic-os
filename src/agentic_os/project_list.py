"""One source for project lists. Every entry has a kind: "project" or "container".

A container is a folder that holds projects (for example a folder of repos). Rule, generic:
the folder has 2 or more child folders that are projects, at least half of its child folders are
projects, and it has no strong project marker itself (.git, pyproject.toml, package.json and the like). A bare CLAUDE.md or notes file does not
make a container a project. A project is a folder with any marker. No cache: each call reads the
disk, so a new project shows up at once.
"""
from __future__ import annotations

import os
from pathlib import Path

STRONG_MARKERS = (".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "setup.py",
                  "pom.xml", "build.gradle", "Package.swift", "Gemfile", "requirements.txt",
                  "Makefile", "CMakeLists.txt", "pubspec.yaml", "deno.json")
WEAK_MARKERS = ("CLAUDE.md", "README.md", "AGENTS.md")
MIN_CHILD_PROJECTS = 2


def _has(folder: Path, names: tuple[str, ...]) -> bool:
    return any((folder / n).exists() for n in names)


def has_project_marker(folder: Path) -> bool:
    return _has(folder, STRONG_MARKERS) or _has(folder, ("CLAUDE.md",))


def _child_dirs(folder: Path) -> list[Path]:
    try:
        return [d for d in sorted(folder.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    except OSError:
        return []


def folder_kind(folder: str | Path) -> str:
    """"container" when the folder holds 2+ projects and is not itself a code project."""
    f = Path(folder)
    if _has(f, STRONG_MARKERS):
        return "project"
    kids = _child_dirs(f)
    found = sum(1 for d in kids if has_project_marker(d))
    if found >= MIN_CHILD_PROJECTS and found * 2 >= len(kids):
        return "container"
    return "project"


def list_entries(roots: list[Path], brain_paths: dict[str, str] | None = None) -> list[dict]:
    """Entries {kind, path, name}. Children of each root, plus brain notes that have a Path line.
    The roots themselves appear too, as containers when they hold projects."""
    seen: dict[str, dict] = {}

    def add(name: str, path: str) -> None:
        seen[name] = {"kind": folder_kind(path), "path": path, "name": name}

    for root in roots:
        for d in _child_dirs(root):
            add(d.name, str(d))
        if root.is_dir():
            seen[root.name] = {"kind": "container", "path": str(root), "name": root.name}   # a root holds projects by definition
    for name, folder in (brain_paths or {}).items():
        if os.path.isdir(folder):
            add(name, folder)
    return sorted(seen.values(), key=lambda e: e["name"])


def projects_only(entries: list[dict]) -> dict[str, str]:
    return {e["name"]: e["path"] for e in entries if e["kind"] == "project"}
