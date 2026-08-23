from __future__ import annotations

import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Callable

from .task_model import CATEGORIES, Task, parse_line, to_line

_HEADER = "# {name} tasks\n\n"


def _atomic_write(path: Path, content: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-agentd-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class BrainStore:
    def __init__(self, root: Path):
        self.root = root
        self.tasks_dir = root / "tasks"

    def _path(self, category: str) -> Path:
        if category not in CATEGORIES:
            raise ValueError(f"unknown category: {category!r} (expected one of {CATEGORIES})")
        return self.tasks_dir / f"{category}.md"

    def ensure_files(self) -> None:
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        for cat in CATEGORIES:
            p = self._path(cat)
            if not p.exists():
                _atomic_write(p, _HEADER.format(name=cat.capitalize()))

    def add(self, task: Task, category: str) -> None:
        p = self._path(category)  # validate before touching disk
        self.ensure_files()
        content = p.read_text()
        if not content.endswith("\n"):
            content += "\n"
        _atomic_write(p, content + to_line(task) + "\n")

    def list(
        self, category: str | None = None, include_done: bool = False
    ) -> list[tuple[str, int, Task]]:
        self.ensure_files()
        cats = [category] if category else list(CATEGORIES)
        out: list[tuple[str, int, Task]] = []
        for cat in cats:
            index = 0
            for line in self._path(cat).read_text().splitlines():
                task = parse_line(line)
                if task is None:
                    continue
                index += 1
                if task.done and not include_done:
                    continue
                out.append((cat, index, task))
        return out

    def _mutate(self, category: str, index: int, mutator: Callable[[Task], None]) -> Task:
        p = self._path(category)
        self.ensure_files()
        lines = p.read_text().splitlines()
        seen = 0
        for i, line in enumerate(lines):
            task = parse_line(line)
            if task is None:
                continue
            seen += 1
            if seen == index:
                mutator(task)
                lines[i] = to_line(task)
                _atomic_write(p, "\n".join(lines) + "\n")
                return task
        raise IndexError(f"no task #{index} in {category}")

    def complete(self, category: str, index: int) -> Task:
        return self._mutate(category, index, lambda t: setattr(t, "done", True))

    def defer(self, category: str, index: int, new_due: date) -> Task:
        """Roll a task's due date (panel defer chips: today/tomorrow/Saturday)."""
        return self._mutate(category, index, lambda t: setattr(t, "due", new_due))
