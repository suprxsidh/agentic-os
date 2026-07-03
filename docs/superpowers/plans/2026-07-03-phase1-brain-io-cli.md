# agentic-os Phase 1 — Brain I/O + CLI Capture + RAM Gate — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A working `agentic` CLI that captures, lists, and completes tasks in `~/brain/tasks/*.md` (visible to all Claude Code sessions), plus a measured pyobjc menu-bar skeleton that proves (or refutes) the RAM budget before any UI feature work.

**Architecture:** Pure-stdlib Python package (`src/agentic_os/`) — a deterministic capture parser, an atomic-write markdown task store, and debounced git commits scoped to `tasks/`. The RAM spike is a separate throwaway script (`spike/ram_skeleton.py`) using pyobjc. No LLM, no network, no daemon in this phase.

**Tech Stack:** Python ≥3.12 (3.14.6 installed), `uv` for env/run, pytest, pyobjc-framework-Cocoa (spike only). Zero runtime dependencies for the core package.

## Global Constraints

- Spec: `docs/superpowers/specs/2026-07-03-agentic-os-design.md` — read before deviating.
- Task line format (exact): `- [ ] text !YYYY-MM-DD @client #tag` (due/clients/tags all optional).
- Categories (exact, closed set): `personal`, `work`, `freelance` → files `~/brain/tasks/<category>.md`.
- All brain writes atomic: temp file in same dir + `os.replace`. Never truncate-then-write.
- Git commits to the brain: debounced ≥900s, scoped to `tasks/` paths only, message prefix `agentd:`. Never `git add -A` on the brain repo (would sweep the user's unrelated edits).
- Tests never touch the real `~/brain` — brain root comes from `AGENTIC_BRAIN` env var (default `~/brain`), tests point it at `tmp_path`.
- No new runtime deps without justification against the RAM budget (CLAUDE.md).
- RAM gate threshold: skeleton idle RSS > 300MB after 30 min ⇒ STOP, fall back to Approach B (spec §Architecture) before any Phase 2 work.

---

### Task 1: Package scaffolding + config module

**Files:**
- Create: `pyproject.toml`
- Create: `src/agentic_os/__init__.py`
- Create: `src/agentic_os/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `config.brain_root() -> Path` (honors `AGENTIC_BRAIN` env, default `~/brain`); `config.state_dir() -> Path` (honors `AGENTIC_STATE`, default `~/.config/agentic-os`, created on call). All later tasks use these.

- [ ] **Step 1: Write `pyproject.toml`**

```toml
[project]
name = "agentic-os"
version = "0.1.0"
description = "Always-on personal assistant backed by ~/brain"
requires-python = ">=3.12"
dependencies = []

[project.optional-dependencies]
ui = ["pyobjc-framework-Cocoa>=10.0"]

[dependency-groups]
dev = ["pytest>=8.0"]

[project.scripts]
agentic = "agentic_os.cli:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/agentic_os"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [ ] **Step 2: Write `src/agentic_os/__init__.py`**

```python
"""agentic-os core package."""
```

- [ ] **Step 3: Write the failing test** — `tests/test_config.py`

```python
from pathlib import Path

from agentic_os import config


def test_brain_root_default(monkeypatch):
    monkeypatch.delenv("AGENTIC_BRAIN", raising=False)
    assert config.brain_root() == Path.home() / "brain"


def test_brain_root_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "fakebrain"))
    assert config.brain_root() == tmp_path / "fakebrain"


def test_state_dir_created(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    d = config.state_dir()
    assert d == tmp_path / "state"
    assert d.is_dir()
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd ~/agentic-os && uv run pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError` / `AttributeError` (config module absent). Note: first `uv run` creates `.venv` and installs the package + pytest automatically.

- [ ] **Step 5: Write `src/agentic_os/config.py`**

```python
import os
from pathlib import Path


def brain_root() -> Path:
    return Path(os.environ.get("AGENTIC_BRAIN", str(Path.home() / "brain"))).expanduser()


def state_dir() -> Path:
    d = Path(
        os.environ.get("AGENTIC_STATE", str(Path.home() / ".config" / "agentic-os"))
    ).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d
```

- [ ] **Step 6: Run test to verify it passes**

Run: `uv run pytest tests/test_config.py -v`
Expected: 3 passed

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml src/agentic_os/__init__.py src/agentic_os/config.py tests/test_config.py
git commit -m "feat: package scaffolding + config module (env-overridable brain root)"
```

---

### Task 2: Task model — parse/serialize task lines

**Files:**
- Create: `src/agentic_os/task_model.py`
- Test: `tests/test_task_model.py`

**Interfaces:**
- Produces: `CATEGORIES: tuple[str, ...] = ("personal", "work", "freelance")`; `@dataclass Task(text: str, done: bool = False, due: date | None = None, clients: list[str], tags: list[str])`; `parse_line(line: str) -> Task | None` (None for non-task lines); `to_line(task: Task) -> str`.

- [ ] **Step 1: Write the failing test** — `tests/test_task_model.py`

```python
from datetime import date

from agentic_os.task_model import CATEGORIES, Task, parse_line, to_line


def test_categories_closed_set():
    assert CATEGORIES == ("personal", "work", "freelance")


def test_parse_full_line():
    t = parse_line("- [ ] invoice Acme !2026-07-10 @acme #billing")
    assert t == Task(
        text="invoice Acme",
        done=False,
        due=date(2026, 7, 10),
        clients=["acme"],
        tags=["billing"],
    )


def test_parse_done_line():
    t = parse_line("- [x] ship report")
    assert t.done is True
    assert t.text == "ship report"
    assert t.due is None


def test_parse_non_task_lines():
    assert parse_line("# Personal tasks") is None
    assert parse_line("") is None
    assert parse_line("some prose") is None


def test_round_trip():
    line = "- [ ] invoice Acme !2026-07-10 @acme #billing"
    assert to_line(parse_line(line)) == line


def test_to_line_minimal():
    assert to_line(Task(text="buy milk")) == "- [ ] buy milk"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_task_model.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.task_model'`

- [ ] **Step 3: Write `src/agentic_os/task_model.py`**

```python
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

CATEGORIES: tuple[str, ...] = ("personal", "work", "freelance")

_LINE_RE = re.compile(r"^- \[( |x)\] (.+)$")
_DUE_RE = re.compile(r"!(\d{4}-\d{2}-\d{2})")
_CLIENT_RE = re.compile(r"@([\w-]+)")
_TAG_RE = re.compile(r"#([\w-]+)")


@dataclass
class Task:
    text: str
    done: bool = False
    due: date | None = None
    clients: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


def parse_line(line: str) -> Task | None:
    m = _LINE_RE.match(line.strip())
    if not m:
        return None
    body = m.group(2)
    due_m = _DUE_RE.search(body)
    text = _TAG_RE.sub("", _CLIENT_RE.sub("", _DUE_RE.sub("", body)))
    return Task(
        text=re.sub(r"\s+", " ", text).strip(),
        done=m.group(1) == "x",
        due=date.fromisoformat(due_m.group(1)) if due_m else None,
        clients=_CLIENT_RE.findall(body),
        tags=_TAG_RE.findall(body),
    )


def to_line(task: Task) -> str:
    parts = [f"- [{'x' if task.done else ' '}] {task.text}"]
    if task.due:
        parts.append(f"!{task.due.isoformat()}")
    parts.extend(f"@{c}" for c in task.clients)
    parts.extend(f"#{t}" for t in task.tags)
    return " ".join(parts)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_task_model.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/task_model.py tests/test_task_model.py
git commit -m "feat: task line model — parse/serialize markdown checkbox format"
```

---

### Task 3: Capture parser — natural language → Task + category

**Files:**
- Create: `src/agentic_os/parser.py`
- Test: `tests/test_parser.py`

**Interfaces:**
- Consumes: `Task`, `CATEGORIES` from `agentic_os.task_model`.
- Produces: `parse_capture(raw: str, today: date) -> tuple[Task, str]` — deterministic, no LLM. Category rules (in priority order): explicit `#personal|#work|#freelance` tag wins (and is removed from tags); else any `@client` present ⇒ `freelance`; else `personal`. Date words handled: `!YYYY-MM-DD`, `today`, `tonight`, `tomorrow`, weekday names (next future occurrence — a bare weekday matching today means *next* week). `today` is a parameter for testability; the CLI passes `date.today()`.

- [ ] **Step 1: Write the failing test** — `tests/test_parser.py`

```python
from datetime import date

from agentic_os.parser import parse_capture

# 2026-07-01 is a Wednesday
WED = date(2026, 7, 1)


def test_plain_text_defaults_personal_no_due():
    task, cat = parse_capture("buy milk", today=WED)
    assert (task.text, cat, task.due) == ("buy milk", "personal", None)


def test_explicit_iso_due():
    task, _ = parse_capture("invoice Acme !2026-07-10", today=WED)
    assert task.due == date(2026, 7, 10)
    assert task.text == "invoice Acme"


def test_weekday_word():
    task, _ = parse_capture("pay rent by friday", today=WED)
    assert task.due == date(2026, 7, 3)
    assert task.text == "pay rent"


def test_weekday_today_means_next_week():
    task, _ = parse_capture("standup notes wednesday", today=WED)
    assert task.due == date(2026, 7, 8)


def test_today_and_tomorrow():
    t1, _ = parse_capture("call mom today", today=WED)
    t2, _ = parse_capture("call dad tomorrow", today=WED)
    assert t1.due == WED
    assert t2.due == date(2026, 7, 2)
    assert t1.text == "call mom"
    assert t2.text == "call dad"


def test_client_implies_freelance():
    task, cat = parse_capture("send draft @acme", today=WED)
    assert cat == "freelance"
    assert task.clients == ["acme"]
    assert task.text == "send draft"


def test_explicit_category_tag_wins_and_is_stripped():
    task, cat = parse_capture("expense report #work @acme", today=WED)
    assert cat == "work"
    assert task.tags == []
    assert task.clients == ["acme"]


def test_other_tags_kept():
    task, cat = parse_capture("read paper #reading", today=WED)
    assert cat == "personal"
    assert task.tags == ["reading"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_parser.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.parser'`

- [ ] **Step 3: Write `src/agentic_os/parser.py`**

```python
from __future__ import annotations

import re
from datetime import date, timedelta

from .task_model import CATEGORIES, Task

_WEEKDAYS = {
    name: i
    for i, name in enumerate(
        ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    )
}


def _next_weekday(today: date, target: int) -> date:
    delta = (target - today.weekday()) % 7
    return today + timedelta(days=delta or 7)


def parse_capture(raw: str, today: date) -> tuple[Task, str]:
    """Deterministically parse a capture string. Returns (task, category)."""
    body = raw.strip()
    due: date | None = None

    iso = re.search(r"!(\d{4}-\d{2}-\d{2})", body)
    if iso:
        due = date.fromisoformat(iso.group(1))
        body = body.replace(iso.group(0), "")
    elif re.search(r"\b(today|tonight)\b", body, re.I):
        due = today
        body = re.sub(r"\b(by\s+)?(today|tonight)\b", "", body, flags=re.I)
    elif re.search(r"\btomorrow\b", body, re.I):
        due = today + timedelta(days=1)
        body = re.sub(r"\b(by\s+)?tomorrow\b", "", body, flags=re.I)
    else:
        for name, idx in _WEEKDAYS.items():
            if re.search(rf"\b{name}\b", body, re.I):
                due = _next_weekday(today, idx)
                body = re.sub(rf"\b(by\s+|on\s+)?{name}\b", "", body, flags=re.I)
                break

    clients = re.findall(r"@([\w-]+)", body)
    tags = re.findall(r"#([\w-]+)", body)
    body = re.sub(r"[@#][\w-]+", "", body)

    category = "personal"
    cat_tags = [t for t in tags if t in CATEGORIES]
    if cat_tags:
        category = cat_tags[0]
        tags = [t for t in tags if t not in CATEGORIES]
    elif clients:
        category = "freelance"

    text = re.sub(r"\s+", " ", body).strip(" ,.")
    return Task(text=text, due=due, clients=clients, tags=tags), category
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_parser.py -v`
Expected: 8 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/parser.py tests/test_parser.py
git commit -m "feat: deterministic capture parser (dates, category rules, tags) — zero LLM"
```

---

### Task 4: BrainStore — atomic markdown task store

**Files:**
- Create: `src/agentic_os/brain.py`
- Test: `tests/test_brain.py`

**Interfaces:**
- Consumes: `Task`, `CATEGORIES`, `parse_line`, `to_line` from `agentic_os.task_model`.
- Produces: `class BrainStore(root: Path)` with `ensure_files() -> None`, `add(task: Task, category: str) -> None`, `list(category: str | None = None, include_done: bool = False) -> list[tuple[str, int, Task]]` (tuples are `(category, index, task)`; **index counts every task line in the file, including done ones**, so indices shown by `list` stay valid for `complete` even when done tasks are hidden), `complete(category: str, index: int) -> Task` (raises `IndexError` if absent; `ValueError` for unknown category). Module-level `_atomic_write(path: Path, content: str) -> None`.

- [ ] **Step 1: Write the failing test** — `tests/test_brain.py`

```python
from datetime import date

import pytest

from agentic_os.brain import BrainStore
from agentic_os.task_model import Task


@pytest.fixture
def store(tmp_path):
    return BrainStore(tmp_path)


def test_ensure_files_creates_category_files(store, tmp_path):
    store.ensure_files()
    for cat in ("personal", "work", "freelance"):
        p = tmp_path / "tasks" / f"{cat}.md"
        assert p.exists()
        assert p.read_text().startswith(f"# {cat.capitalize()} tasks")


def test_add_and_list(store):
    store.add(Task(text="buy milk"), "personal")
    store.add(Task(text="invoice Acme", due=date(2026, 7, 10), clients=["acme"]), "freelance")
    rows = store.list()
    assert [(c, i, t.text) for c, i, t in rows] == [
        ("personal", 1, "buy milk"),
        ("freelance", 1, "invoice Acme"),
    ]


def test_list_single_category(store):
    store.add(Task(text="a"), "work")
    store.add(Task(text="b"), "personal")
    rows = store.list("work")
    assert len(rows) == 1
    assert rows[0][2].text == "a"


def test_complete_marks_done_and_survives_reload(store, tmp_path):
    store.add(Task(text="a"), "personal")
    store.add(Task(text="b"), "personal")
    done = store.complete("personal", 1)
    assert done.text == "a"
    content = (tmp_path / "tasks" / "personal.md").read_text()
    assert "- [x] a" in content
    assert "- [ ] b" in content


def test_indices_stable_after_completion(store):
    store.add(Task(text="a"), "personal")
    store.add(Task(text="b"), "personal")
    store.complete("personal", 1)
    rows = store.list("personal")  # done hidden by default
    assert [(i, t.text) for _, i, t in rows] == [(2, "b")]
    done_again = store.complete("personal", 2)
    assert done_again.text == "b"


def test_complete_missing_index_raises(store):
    store.ensure_files()
    with pytest.raises(IndexError):
        store.complete("personal", 5)


def test_unknown_category_raises(store):
    with pytest.raises(ValueError):
        store.add(Task(text="x"), "chores")


def test_add_preserves_manual_edits(store, tmp_path):
    store.ensure_files()
    p = tmp_path / "tasks" / "personal.md"
    p.write_text(p.read_text() + "- [ ] manually added by a Claude session\n")
    store.add(Task(text="from app"), "personal")
    content = p.read_text()
    assert "manually added by a Claude session" in content
    assert "from app" in content
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_brain.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.brain'`

- [ ] **Step 3: Write `src/agentic_os/brain.py`**

```python
from __future__ import annotations

import os
import tempfile
from pathlib import Path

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

    def complete(self, category: str, index: int) -> Task:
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
                task.done = True
                lines[i] = to_line(task)
                _atomic_write(p, "\n".join(lines) + "\n")
                return task
        raise IndexError(f"no task #{index} in {category}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_brain.py -v`
Expected: 8 passed

- [ ] **Step 5: Run the whole suite**

Run: `uv run pytest -v`
Expected: all tests from Tasks 1–4 pass (25 total)

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/brain.py tests/test_brain.py
git commit -m "feat: BrainStore — atomic markdown task store over ~/brain/tasks"
```

---

### Task 5: Debounced, path-scoped git commits

**Files:**
- Create: `src/agentic_os/gitops.py`
- Test: `tests/test_gitops.py`

**Interfaces:**
- Consumes: nothing internal (stdlib `subprocess`, `time`).
- Produces: `DEBOUNCE_SECONDS = 900`; `maybe_commit(root: Path, state_file: Path, message: str, paths: tuple[str, ...] = ("tasks",), now: float | None = None, force: bool = False) -> bool` — returns True iff a commit was made. Rules: skip if `now - last < DEBOUNCE_SECONDS` (unless `force`); skip if nothing dirty under `paths`; `git add` **only** `paths`; on success write `now` to `state_file`. Never raises on git failure — returns False (caller journals; the CLI must keep working in a broken git state).

- [ ] **Step 1: Write the failing test** — `tests/test_gitops.py`

```python
import subprocess

import pytest

from agentic_os.gitops import DEBOUNCE_SECONDS, maybe_commit


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "t"], check=True)
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "personal.md").write_text("# Personal tasks\n")
    return tmp_path


def _log(repo):
    r = subprocess.run(
        ["git", "-C", str(repo), "log", "--oneline"], capture_output=True, text=True
    )
    return r.stdout.strip().splitlines()


def test_commits_when_dirty_and_interval_elapsed(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    assert maybe_commit(repo, state, "agentd: test", now=1000.0) is True
    assert len(_log(repo)) == 1
    assert "agentd: test" in _log(repo)[0]
    assert state.read_text() == "1000.0"


def test_debounce_blocks_second_commit(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    maybe_commit(repo, state, "agentd: first", now=1000.0)
    (repo / "tasks" / "personal.md").write_text("# Personal tasks\n- [ ] new\n")
    assert maybe_commit(repo, state, "agentd: second", now=1000.0 + DEBOUNCE_SECONDS - 1) is False
    assert maybe_commit(repo, state, "agentd: second", now=1000.0 + DEBOUNCE_SECONDS + 1) is True
    assert len(_log(repo)) == 2


def test_force_bypasses_debounce(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    maybe_commit(repo, state, "agentd: first", now=1000.0)
    (repo / "tasks" / "personal.md").write_text("# Personal tasks\n- [ ] new\n")
    assert maybe_commit(repo, state, "agentd: forced", now=1001.0, force=True) is True


def test_clean_tree_no_commit(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    maybe_commit(repo, state, "agentd: first", now=1000.0)
    assert maybe_commit(repo, state, "agentd: nothing", now=99999.0) is False


def test_only_scoped_paths_committed(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    (repo / "unrelated.md").write_text("user's own uncommitted edit\n")
    assert maybe_commit(repo, state, "agentd: scoped", now=1000.0) is True
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    assert "unrelated.md" in status  # left untouched, uncommitted


def test_not_a_repo_returns_false(tmp_path):
    plain = tmp_path / "plain"
    (plain / "tasks").mkdir(parents=True)
    state = tmp_path / "last_commit"
    assert maybe_commit(plain, state, "agentd: nope", now=1000.0) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_gitops.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.gitops'`

- [ ] **Step 3: Write `src/agentic_os/gitops.py`**

```python
from __future__ import annotations

import subprocess
import time
from pathlib import Path

DEBOUNCE_SECONDS = 900


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True
    )


def maybe_commit(
    root: Path,
    state_file: Path,
    message: str,
    paths: tuple[str, ...] = ("tasks",),
    now: float | None = None,
    force: bool = False,
) -> bool:
    now = time.time() if now is None else now
    try:
        last = float(state_file.read_text().strip())
    except (OSError, ValueError):
        last = 0.0
    if not force and now - last < DEBOUNCE_SECONDS:
        return False

    dirty = _git(root, "status", "--porcelain", "--", *paths)
    if dirty.returncode != 0 or not dirty.stdout.strip():
        return False
    if _git(root, "add", "--", *paths).returncode != 0:
        return False
    if _git(root, "commit", "-m", message).returncode != 0:
        return False
    try:
        state_file.write_text(str(now))
    except OSError:
        pass
    return True
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_gitops.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/gitops.py tests/test_gitops.py
git commit -m "feat: debounced path-scoped git commits for the brain repo"
```

---

### Task 6: CLI — `agentic add / list / done / sync` + live brain integration

**Files:**
- Create: `src/agentic_os/cli.py`
- Test: `tests/test_cli.py`
- Modify (live, outside repo): `~/brain/README.md` (add `tasks/` to Layout section), `~/.claude/CLAUDE.md` (one-line task-format note under Second brain section), `~/brain/projects/agentic-os.md` (state update)

**Interfaces:**
- Consumes: everything from Tasks 1–5 (exact names in their Produces blocks).
- Produces: `cli.main(argv: list[str] | None = None) -> int`, console script `agentic`. Output formats (exact): add → `added to {category}: {text}` + ` (due {YYYY-MM-DD})` if due; list rows → `[ ] {category}:{index}  {text}` + `  !{due}` + ` @client`/` #tag` suffixes; done → `done: {text}`; sync → `committed` or `nothing to commit`.

- [ ] **Step 1: Write the failing test** — `tests/test_cli.py`

```python
import subprocess

import pytest

from agentic_os import cli


@pytest.fixture
def env(monkeypatch, tmp_path):
    brain = tmp_path / "brain"
    brain.mkdir()
    subprocess.run(["git", "init", "-q", str(brain)], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.name", "t"], check=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    return brain


def test_add_writes_brain_file(env, capsys):
    assert cli.main(["add", "invoice Acme !2026-07-10 @acme"]) == 0
    out = capsys.readouterr().out
    assert "added to freelance: invoice Acme (due 2026-07-10)" in out
    assert "- [ ] invoice Acme !2026-07-10 @acme" in (env / "tasks" / "freelance.md").read_text()


def test_list_shows_open_tasks(env, capsys):
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    cli.main(["list"])
    out = capsys.readouterr().out
    assert "[ ] personal:1  buy milk" in out


def test_done_completes(env, capsys):
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    assert cli.main(["done", "personal", "1"]) == 0
    assert "done: buy milk" in capsys.readouterr().out
    assert "- [x] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_sync_commits(env, capsys):
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    cli.main(["sync"])  # add may have already committed (debounce state fresh) — sync then no-ops
    log = subprocess.run(
        ["git", "-C", str(env), "log", "--oneline"], capture_output=True, text=True
    ).stdout
    assert "agentd:" in log


def test_empty_list(env, capsys):
    cli.main(["list"])
    assert "no open tasks" in capsys.readouterr().out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.cli'`

- [ ] **Step 3: Write `src/agentic_os/cli.py`**

```python
from __future__ import annotations

import argparse
import sys
from datetime import date

from .brain import BrainStore
from .config import brain_root, state_dir
from .gitops import maybe_commit
from .parser import parse_capture


def _commit(message: str, force: bool = False) -> bool:
    return maybe_commit(brain_root(), state_dir() / "last_commit", message, force=force)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agentic", description="brain-backed task capture")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="capture a task in natural language")
    p_add.add_argument("text", nargs="+")

    p_list = sub.add_parser("list", help="list open tasks")
    p_list.add_argument("category", nargs="?", default=None)
    p_list.add_argument("--all", action="store_true", help="include completed tasks")

    p_done = sub.add_parser("done", help="complete a task by category and index")
    p_done.add_argument("category")
    p_done.add_argument("index", type=int)

    sub.add_parser("sync", help="commit pending brain task changes now")

    args = ap.parse_args(argv)
    store = BrainStore(brain_root())

    if args.cmd == "add":
        task, category = parse_capture(" ".join(args.text), today=date.today())
        store.add(task, category)
        due = f" (due {task.due.isoformat()})" if task.due else ""
        print(f"added to {category}: {task.text}{due}")
        _commit(f"agentd: add task ({category})")
    elif args.cmd == "list":
        rows = store.list(args.category, include_done=args.all)
        if not rows:
            print("no open tasks")
        for cat, idx, t in rows:
            mark = "x" if t.done else " "
            due = f"  !{t.due.isoformat()}" if t.due else ""
            extra = "".join(f" @{c}" for c in t.clients) + "".join(f" #{g}" for g in t.tags)
            print(f"[{mark}] {cat}:{idx}  {t.text}{due}{extra}")
    elif args.cmd == "done":
        task = store.complete(args.category, args.index)
        print(f"done: {task.text}")
        _commit(f"agentd: complete task ({args.category})")
    elif args.cmd == "sync":
        print("committed" if _commit("agentd: sync tasks", force=True) else "nothing to commit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run full suite**

Run: `uv run pytest -v`
Expected: all tests pass (30 total)

- [ ] **Step 5: Live smoke test against the real brain**

```bash
cd ~/agentic-os
uv run agentic add "test task from phase 1 smoke"
uv run agentic list
uv run agentic done personal 1
uv run agentic sync
cd ~/brain && git log --oneline -3 && git show --stat HEAD
```

Expected: task appears in `~/brain/tasks/personal.md`, gets completed, and the brain log shows `agentd:`-prefixed commits touching only `tasks/`. Leave the completed smoke task in place — it's proof-of-integration for other Claude sessions.

- [ ] **Step 6: Propagate conventions**

Add to `~/brain/README.md` Layout section (after the `projects/` bullet):

```markdown
- `tasks/{personal,work,freelance}.md` — shared task lists, written by both Claude sessions and the agentic-os app. Line format: `- [ ] text !YYYY-MM-DD @client #tag`. Complete by flipping `[ ]`→`[x]`, never delete lines.
```

Add to `~/.claude/CLAUDE.md` under the "Second brain" section:

```markdown
Tasks live in `~/brain/tasks/{personal,work,freelance}.md` (format: `- [ ] text !YYYY-MM-DD @client #tag`) — read/write them there, shared with the agentic-os menu-bar app (~/agentic-os).
```

- [ ] **Step 7: Commit (both repos)**

```bash
cd ~/agentic-os && git add src/agentic_os/cli.py tests/test_cli.py && git commit -m "feat: agentic CLI — add/list/done/sync against the live brain"
cd ~/brain && git add README.md tasks/ && git commit -m "tasks/: shared task-list convention (agentic-os phase 1)"
```

---

### Task 7: RAM gate — pyobjc skeleton + measurement

**Files:**
- Create: `spike/ram_skeleton.py`
- Create: `docs/RAM_GATE.md` (measurement record)
- Modify: `~/brain/projects/agentic-os.md` (record verdict)

**Interfaces:**
- Consumes: nothing from the package — deliberately standalone throwaway.
- Produces: a GO / NO-GO verdict recorded in `docs/RAM_GATE.md`. GO = proceed to Phase 2 on pyobjc. NO-GO (idle RSS > 300MB) = Phase 2 plan must use Approach B (tiny native shell + Python worker) from the spec.

- [ ] **Step 1: Install the UI extra**

Run: `cd ~/agentic-os && uv sync --extra ui`
Expected: pyobjc-framework-Cocoa (and its pyobjc-core dep) installed into `.venv`

- [ ] **Step 2: Write `spike/ram_skeleton.py`**

```python
"""RAM gate skeleton: menu-bar item + toggleable panel. No features.

Run:      uv run python spike/ram_skeleton.py
Measure:  ps -o rss= -p <pid> | awk '{printf "%.1f MB\n", $1/1024}'
Gate:     >300MB idle RSS after 30 min => fall back to Approach B.
"""
import os

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSStatusBar,
    NSTextField,
    NSVariableStatusItemLength,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, note):
        self.status = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        self.status.button().setTitle_("⊙")
        self.status.button().setTarget_(self)
        self.status.button().setAction_("togglePanel:")

        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 480, 320),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os RAM spike")
        label = NSTextField.labelWithString_(f"pid {os.getpid()} — measure my RSS")
        label.setFrame_(NSMakeRect(20, 140, 440, 40))
        self.panel.contentView().addSubview_(label)
        self.panel.center()

    def togglePanel_(self, sender):
        if self.panel.isVisible():
            self.panel.orderOut_(None)
        else:
            self.panel.makeKeyAndOrderFront_(None)


def main():
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    print(f"spike running, pid={os.getpid()} — ⊙ should be in the menu bar")
    app.run()


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Launch and verify it works**

Run: `uv run python spike/ram_skeleton.py &` — confirm ⊙ appears in the menu bar, click it, panel toggles.
Then immediately record baseline: `ps -o rss= -p <printed pid> | awk '{printf "%.1f MB\n", $1/1024}'`

- [ ] **Step 4: Idle measurement (30+ min)**

Leave it running ≥30 min while doing other work, then re-measure RSS with the same command (3 samples, 5 min apart). Also click-toggle the panel a few times and re-measure (checks for obvious leaks).

- [ ] **Step 5: Record the verdict in `docs/RAM_GATE.md`**

```markdown
# RAM Gate — pyobjc skeleton measurement

Date: <fill with actual date of measurement>
Hardware: M3 MacBook Pro, macOS <version>
Skeleton: spike/ram_skeleton.py (NSStatusItem + NSPanel, pyobjc-framework-Cocoa <version>)

| Sample | Uptime | RSS |
|---|---|---|
| baseline | ~1 min | <measured> MB |
| idle 1 | ~30 min | <measured> MB |
| idle 2 | ~35 min | <measured> MB |
| idle 3 | ~40 min | <measured> MB |
| after 10 panel toggles | — | <measured> MB |

**Verdict: GO / NO-GO** (threshold: 300MB idle)
**Decision:** <proceed with pyobjc for Phase 2 | switch Phase 2 plan to Approach B>
```

(The table values are measurements to take at execution time, not placeholders in the plan's sense — the file is the *record* of the experiment.)

- [ ] **Step 6: Kill the spike, update brain project file, commit**

```bash
kill <pid>
cd ~/agentic-os && git add spike/ram_skeleton.py docs/RAM_GATE.md && git commit -m "spike: RAM gate skeleton + measurement record"
```

Update `~/brain/projects/agentic-os.md`: current state → "Phase 1 shipped (CLI live against brain); RAM gate verdict: <GO/NO-GO, N MB idle>", next actions → Phase 2 plan. Commit brain.

---

## Verification (whole plan)

1. `uv run pytest -v` — all green.
2. `uv run agentic add "invoice acme by friday @acme" && uv run agentic list` — task shows under `freelance` with next Friday's date.
3. Open a **different** Claude Code session (any install) and ask it to read `~/brain/tasks/freelance.md` — the task must be visible there. This is the core requirement's proof.
4. `docs/RAM_GATE.md` contains real numbers and an explicit GO/NO-GO.
