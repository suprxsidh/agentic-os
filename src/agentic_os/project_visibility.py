# src/agentic_os/project_visibility.py
"""Per-project panel visibility, persisted in state_dir() (not ~/brain — this
is a display preference, not durable brain data). 16 projects currently all
render at once; the Manage toggle lets the user hide the ones he isn't
actively working, without deleting or archiving the project file itself."""
from __future__ import annotations

import json
from pathlib import Path

_FILENAME = "project_visibility.json"


def _path(state_dir: Path) -> Path:
    return state_dir / _FILENAME


def load_hidden(state_dir: Path) -> set[str]:
    """Set of hidden project stems. Missing file, unreadable JSON, or JSON
    that isn't the expected shape (bare string/number/list/null — see
    CLAUDE.md's JSON state-file lesson) all degrade to "nothing hidden"
    rather than crashing the board rebuild."""
    path = _path(state_dir)
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return set()
    hidden = data.get("hidden") if isinstance(data, dict) else None
    return set(hidden) if isinstance(hidden, list) else set()


def toggle_hidden(state_dir: Path, stem: str) -> bool:
    """Flip `stem`'s hidden state and persist. Returns the new state
    (True = now hidden, False = now visible)."""
    hidden = load_hidden(state_dir)
    if stem in hidden:
        hidden.discard(stem)
        now_hidden = False
    else:
        hidden.add(stem)
        now_hidden = True
    _path(state_dir).write_text(json.dumps({"hidden": sorted(hidden)}))
    return now_hidden
