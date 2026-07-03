from __future__ import annotations

from datetime import date

from .brain import BrainStore
from .config import brain_root, state_dir
from .gitops import maybe_commit
from .parser import parse_capture


def submit_capture(raw: str, today: date | None = None) -> str:
    """Parse, store, debounce-commit capture string. Returns confirmation message."""
    task, category = parse_capture(raw, today=today or date.today())
    BrainStore(brain_root()).add(task, category)
    maybe_commit(brain_root(), state_dir() / "last_commit", f"agentd: add task ({category})")
    due = f" (due {task.due.isoformat()})" if task.due else ""
    return f"added to {category}: {task.text}{due}"
