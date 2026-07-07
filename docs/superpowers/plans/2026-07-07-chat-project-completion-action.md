# Chat Project-Completion Action Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the panel chat mark a project's `## Next 3 actions` item done in `~/brain/projects/<name>.md`, via a new `complete_project_action` chat action, so telling the chat "X is done" actually updates the board.

**Architecture:** A write-side sibling to `projects_reader.py`'s existing read-only parser, sharing its section-boundary logic so read and write can never disagree about what "the list" is. Registered into the existing `ActionSpec` registry in `actions.py` (immediate execution, same shape as `complete_task`). Wired into `chat.py`'s system prompt and its two `maybe_commit` calls.

**Tech Stack:** Python 3.12+, pytest, no new dependencies.

## Global Constraints

- Scope is `## Next 3 actions` only — never touch `Current state`/`Blocked on`/`Notes`.
- Reference shape: `{"project": "<file-stem>", "index": <1-based int>}` — exact, case-sensitive match against an existing `~/brain/projects/<project>.md`. Never auto-create a project file.
- Execution policy: immediate (not confirm-policy) — matches `complete_task`'s precedent, since `project`+`index` is unambiguous by construction (`render_plate` already shows the model this exact numbering).
- All error paths raise `ValueError` — never a bare `FileNotFoundError` or a new exception type. `chat.py`'s `_dispatch`/`execute_pending` only catch `(KeyError, ValueError, TypeError, IndexError)` plus `CalendarWriteDenied`; anything else would propagate uncaught.
- No symmetric "add" action in this pass (YAGNI — nothing asked for it).
- Placeholder text for an emptied list must come from the existing `_PLACEHOLDER` constant (`"(update from latest session)"`) — do not hardcode a different string.
- `chat.py`'s two `maybe_commit(..., paths=("tasks", "memories"))` calls must widen to include `"projects"`, or a project-file edit silently never gets git-committed.

---

### Task 1: `projects_reader.py` — shared section-bounds helper + write function

**Files:**
- Modify: `src/agentic_os/projects_reader.py` (all 42 lines — refactors `_extract_next_actions`, adds `complete_next_action`)
- Test: `tests/test_projects_reader.py`

**Interfaces:**
- Consumes: nothing new (stdlib `re`, `pathlib.Path` already imported).
- Produces: `complete_next_action(brain_root: Path, project: str, index: int) -> str` — removes the 1-based `index`'th item from `project`'s Next 3 actions, renumbers what's left (or writes the `_PLACEHOLDER` line if now empty), writes the file, returns the removed item's text. Raises `ValueError` on unknown project, missing section, or out-of-range index. Task 2 calls this by exact name/signature.

- [ ] **Step 1: Write the failing tests for the refactor + new function**

Append to `tests/test_projects_reader.py`:

```python
from agentic_os.projects_reader import complete_next_action, read_next_actions
import pytest


def test_complete_removes_and_renumbers_middle_item(tmp_path):
    _write(
        tmp_path,
        "agentic-os",
        "# Agentic OS\n\n## Next 3 actions\n1. First\n2. Second\n3. Third\n",
    )
    removed = complete_next_action(tmp_path, "agentic-os", 2)
    assert removed == "Second"
    assert read_next_actions(tmp_path) == [("agentic-os", ["First", "Third"])]


def test_complete_last_item_writes_placeholder(tmp_path):
    _write(tmp_path, "solo", "## Next 3 actions\n1. Only thing\n")
    removed = complete_next_action(tmp_path, "solo", 1)
    assert removed == "Only thing"
    assert read_next_actions(tmp_path) == []
    text = (tmp_path / "projects" / "solo.md").read_text()
    assert "1. (update from latest session)" in text


def test_complete_unknown_project_raises_value_error(tmp_path):
    with pytest.raises(ValueError, match="no project file"):
        complete_next_action(tmp_path, "does-not-exist", 1)


def test_complete_index_out_of_range_raises_value_error(tmp_path):
    _write(tmp_path, "agentic-os", "## Next 3 actions\n1. Only one\n")
    with pytest.raises(ValueError, match="out of range"):
        complete_next_action(tmp_path, "agentic-os", 2)
    with pytest.raises(ValueError, match="out of range"):
        complete_next_action(tmp_path, "agentic-os", 0)


def test_complete_no_section_raises_value_error(tmp_path):
    _write(tmp_path, "no-section", "# Title\n\nJust prose.\n")
    with pytest.raises(ValueError, match="no '## Next 3 actions' section"):
        complete_next_action(tmp_path, "no-section", 1)


def test_complete_preserves_surrounding_sections(tmp_path):
    _write(
        tmp_path,
        "kai-2",
        "## Next 3 actions\n1. Absorb Spotify\n2. Ship UI\n\n"
        "## Standing constraints\n1. Not a next action\n",
    )
    complete_next_action(tmp_path, "kai-2", 1)
    text = (tmp_path / "projects" / "kai-2.md").read_text()
    assert "## Standing constraints\n1. Not a next action" in text
    assert read_next_actions(tmp_path) == [("kai-2", ["Ship UI"])]
```

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `pytest tests/test_projects_reader.py -v`
Expected: the 6 new tests FAIL with `ImportError: cannot import name 'complete_next_action'`. The 6 pre-existing tests still PASS (untouched so far).

- [ ] **Step 3: Refactor `_extract_next_actions` onto a shared line-based helper, add `complete_next_action`**

Replace the full contents of `src/agentic_os/projects_reader.py` with:

```python
from __future__ import annotations

import re
from pathlib import Path

_SECTION_RE = re.compile(r"^## Next 3 actions\s*$", re.M)
_HEADING_RE = re.compile(r"^#{1,6}\s", re.M)
_ITEM_RE = re.compile(r"^\d+\.\s*(.+)$")
_PLACEHOLDER = "(update from latest session)"


def _find_section_lines(lines: list[str]) -> tuple[int, int] | None:
    """Line-index bounds (start inclusive, end exclusive) of the Next 3
    actions section body: start is the line right after the heading, end
    is the next heading line or len(lines) if there isn't one. Shared by
    the read path and the write path so they can never disagree about
    what counts as "the list"."""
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
    """(line_index, item_text) for each real numbered item in lines[start:end],
    skipping blank/placeholder lines. line_index is an absolute index into
    `lines`, so callers can splice the original list precisely."""
    items = []
    for i in range(start, end):
        im = _ITEM_RE.match(lines[i].strip())
        if im and im.group(1).strip() and im.group(1).strip() != _PLACEHOLDER:
            items.append((i, im.group(1).strip()))
    return items


def _extract_next_actions(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    bounds = _find_section_lines(lines)
    if bounds is None:
        return []
    start, end = bounds
    return [item for _, item in _parse_items(lines, start, end)]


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


def complete_next_action(brain_root: Path, project: str, index: int) -> str:
    """Remove the 1-based `index`'th item from `project`'s Next 3 actions,
    renumber what's left, write the file, return the removed item's text.
    Raises ValueError on unknown project, a project file with no Next 3
    actions section, or an out-of-range index — all caught by chat.py's
    existing per-command error handling."""
    path = brain_root / "projects" / f"{project}.md"
    if not path.exists():
        raise ValueError(f"no project file for {project!r}")

    text = path.read_text()
    lines = text.splitlines(keepends=True)
    bounds = _find_section_lines(lines)
    if bounds is None:
        raise ValueError(f"{project!r} has no '## Next 3 actions' section")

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

    lines[start:end] = new_body
    path.write_text("".join(lines))
    return removed_text
```

- [ ] **Step 4: Run tests to verify everything passes**

Run: `pytest tests/test_projects_reader.py -v`
Expected: all 12 tests (6 pre-existing + 6 new) PASS. The pre-existing tests passing confirms the `_extract_next_actions` refactor is behavior-preserving.

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/projects_reader.py tests/test_projects_reader.py
git commit -m "feat: add complete_next_action write path to projects_reader"
```

---

### Task 2: `actions.py` — register `complete_project_action`

**Files:**
- Modify: `src/agentic_os/actions.py` (add one import, one handler function, one registry entry)
- Test: `tests/test_actions.py`

**Interfaces:**
- Consumes: `complete_next_action(brain_root: Path, project: str, index: int) -> str` from Task 1 (raises `ValueError`).
- Produces: `ACTIONS["complete_project_action"]` — an `ActionSpec("immediate", _complete_project_action)`. Task 3's system prompt and tests reference the literal action name `"complete_project_action"` and its `{"project": ..., "index": ...}` command shape.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_actions.py`:

```python
def test_registry_has_complete_project_action_as_immediate():
    assert ACTIONS["complete_project_action"].execute == "immediate"
    assert ACTIONS["complete_project_action"].propose is None


def test_run_action_complete_project_action_removes_item(env):
    projects = env / "projects"
    projects.mkdir()
    (projects / "blue-ocean.md").write_text("## Next 3 actions\n1. Write Plan 2\n")
    result = run_action(_ctx(env), {
        "action": "complete_project_action", "project": "blue-ocean", "index": 1,
    })
    assert result == "removed from blue-ocean next actions: Write Plan 2"
    assert (projects / "blue-ocean.md").read_text().strip().endswith(
        "1. (update from latest session)"
    )


def test_complete_project_action_unknown_project_raises_value_error(env):
    with pytest.raises(ValueError, match="no project file"):
        run_action(_ctx(env), {
            "action": "complete_project_action", "project": "nope", "index": 1,
        })
```

(`ACTIONS`, `run_action`, `pytest`, and the `env`/`_ctx` fixtures are already imported/defined at the top of `tests/test_actions.py` — no new imports needed in the test file.)

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `pytest tests/test_actions.py -v`
Expected: the 3 new tests FAIL with `KeyError: 'complete_project_action'`. Pre-existing tests still PASS.

- [ ] **Step 3: Add the import, handler, and registry entry**

In `src/agentic_os/actions.py`, change the import block (currently):

```python
from . import calendar_write
from .brain import BrainStore
from .capture import submit_capture
```

to:

```python
from . import calendar_write
from .brain import BrainStore
from .capture import submit_capture
from .projects_reader import complete_next_action
```

Add this function directly after `_complete_task` (after its `return f"completed: {task.text}"` line):

```python
def _complete_project_action(ctx: ActionContext, cmd: dict) -> str:
    removed = complete_next_action(ctx.brain_root, cmd["project"], int(cmd["index"]))
    return f"removed from {cmd['project']} next actions: {removed}"
```

In the `ACTIONS` registry dict, add a new entry alongside the existing ones:

```python
ACTIONS: dict[str, ActionSpec] = {
    "add_task": ActionSpec("immediate", _add_task),
    "complete_task": ActionSpec("immediate", _complete_task),
    "complete_project_action": ActionSpec("immediate", _complete_project_action),
    "save_fact": ActionSpec("immediate", _save_fact),
    "create_event": ActionSpec("immediate", _create_event),
    "update_event": ActionSpec("confirm", _update_event, propose=_propose_update),
    "delete_event": ActionSpec("confirm", _delete_event, propose=_propose_delete),
}
```

- [ ] **Step 4: Run tests to verify everything passes**

Run: `pytest tests/test_actions.py -v`
Expected: all tests PASS (pre-existing + 3 new).

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/actions.py tests/test_actions.py
git commit -m "feat: register complete_project_action in the action registry"
```

---

### Task 3: `chat.py` — system prompt entry + `maybe_commit` paths fix

**Files:**
- Modify: `src/agentic_os/chat.py` (system prompt text, two `maybe_commit` calls)
- Test: `tests/test_chat.py`

**Interfaces:**
- Consumes: `ACTIONS["complete_project_action"]` from Task 2 (via the existing `_dispatch`/`run_action` machinery — no direct import needed, `chat.py` already imports `get_spec`/`run_action` from `.actions`).
- Produces: nothing new consumed elsewhere — this is the end-to-end wiring task.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_chat.py`:

```python
def test_complete_project_action_edits_project_file_and_strips_block(env):
    store = BrainStore(env)
    projects = env / "projects"
    projects.mkdir()
    (projects / "blue-ocean.md").write_text("## Next 3 actions\n1. Write Plan 2\n")
    reply = (
        "Nice, marking that done.\n```actions\n"
        '[{"action": "complete_project_action", "project": "blue-ocean", "index": 1}]\n```'
    )
    chain = _FakeChain(reply)
    result = handle_chat_message(store, env, chain, [], "blue-ocean plan 2 is done", TODAY)
    assert result.reply == "Nice, marking that done."
    assert result.actions_taken == ["removed from blue-ocean next actions: Write Plan 2"]
    assert "1. (update from latest session)" in (projects / "blue-ocean.md").read_text()


def test_complete_project_action_commits_the_projects_dir(env):
    store = BrainStore(env)
    projects = env / "projects"
    projects.mkdir()
    (projects / "blue-ocean.md").write_text("## Next 3 actions\n1. Write Plan 2\n")
    reply = (
        'ok\n```actions\n'
        '[{"action": "complete_project_action", "project": "blue-ocean", "index": 1}]\n```'
    )
    handle_chat_message(store, env, _FakeChain(reply), [], "done", TODAY)
    status = subprocess.run(
        ["git", "-C", str(env), "status", "--porcelain"], capture_output=True, text=True
    )
    assert status.stdout.strip() == ""
```

`subprocess` is already imported at the top of `tests/test_chat.py`; `BrainStore`, `_FakeChain`, `handle_chat_message`, `TODAY`, and the `env` fixture are already defined/imported there too — no new imports needed.

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `pytest tests/test_chat.py -v`
Expected: `test_complete_project_action_edits_project_file_and_strips_block` FAILS with `actions_taken == ["error executing action: unknown action: 'complete_project_action'"]` not matching the expected list (the action doesn't exist in the registry from `chat.py`'s perspective until Task 2's code is merged — if Task 2 already landed, this instead fails only because `maybe_commit`'s paths tuple doesn't include `"projects"` yet, so `test_complete_project_action_commits_the_projects_dir` FAILS with a non-empty `git status --porcelain`). Pre-existing tests still PASS.

- [ ] **Step 3: Add the system prompt entry and widen both `maybe_commit` calls**

In `src/agentic_os/chat.py`, in `_SYSTEM_TEMPLATE`, insert a new supported-command line after the `complete_task` line (currently ending `...is the 1-based number shown for that category in the plate/list view.`) and before the `save_fact` line:

```python
- {{"action": "complete_project_action", "project": "...", "index": 1}} — marks a \
project's Next 3 actions item done. "project" must be one of the project names shown \
in context (from the Project next actions block); never invent one. "index" is the \
1-based number shown for that project.
```

So the relevant section of `_SYSTEM_TEMPLATE` reads:

```python
- {{"action": "complete_task", "category": "personal|work|freelance", "index": 1}} — index \
is the 1-based number shown for that category in the plate/list view.
- {{"action": "complete_project_action", "project": "...", "index": 1}} — marks a \
project's Next 3 actions item done. "project" must be one of the project names shown \
in context (from the Project next actions block); never invent one. "index" is the \
1-based number shown for that project.
- {{"action": "save_fact", "content": "the fact to remember"}}
```

Then change both occurrences (in `handle_chat_message` and `execute_pending`) of:

```python
    maybe_commit(
        brain_root, state_dir() / "last_commit", "agentd: chat actions",
        paths=("tasks", "memories"),
    )
```

to:

```python
    maybe_commit(
        brain_root, state_dir() / "last_commit", "agentd: chat actions",
        paths=("tasks", "memories", "projects"),
    )
```

- [ ] **Step 4: Run tests to verify everything passes**

Run: `pytest tests/test_chat.py -v`
Expected: all tests PASS (pre-existing + 2 new).

- [ ] **Step 5: Run the full test suite**

Run: `pytest -q`
Expected: all tests across the project PASS, no regressions.

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/chat.py tests/test_chat.py
git commit -m "feat: wire complete_project_action into chat and fix maybe_commit project scope"
```

- [ ] **Step 7: Manual end-to-end verification**

Restart `agentd` (`pkill -f agentic_os.ui.app`, then relaunch per the project's `run` skill/pattern), open the panel chat, and say something like "mark blue-ocean's Write Plan 2 as done." Confirm: the reply doesn't show a raw ` ```actions ` block, the outcome is visible, and re-opening the board shows the item gone from blue-ocean's Next 3 actions. This is the "never claim done without running the real app" check — do not skip it.
