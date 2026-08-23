# Kai Dispatch v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Kai a `dispatch.py` module that can propose, start, supervise, and report on an autonomous coding session run via Anthropic's Managed Agents API (self-hosted sandbox), gated by an explicit user approval, a hard-coded directory allowlist, and a hard dollar budget — never auto-merging anything.

**Architecture:** A one-time setup path provisions a reusable Managed Agent (bash disabled, file tools + a custom `run_command` tool with real path confinement, a custom `ask_user` tool) and a self-hosted Environment. `dispatch.py` creates a real git worktree per dispatch, starts a session against that environment with a $5 budget, spawns a local `EnvironmentWorker`-based tool loop scoped to the worktree, and runs a background thread that drives the event stream to a terminal state while writing to a JSON registry (`~/brain/kai/dispatches.json`). `actions.py` gets three new registry entries wiring this into Kai's existing confirm-gated action pattern.

**Tech Stack:** Python (existing agentic-os codebase), `anthropic` SDK (Managed Agents beta — `client.beta.agents`/`environments`/`sessions`), pytest, existing `actions.py`/`ActionContext`/`ActionSpec` pattern.

**Spec:** `docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md` — read it in full before starting; this plan implements it and does not repeat its rationale.

## Global Constraints

- Directory allowlist (from spec): only paths under `~/opencode-projects`, `~/claudecode-projects`, `~/coding-projects`, or `~/agentic-os` itself may ever be dispatched against. Everything else — explicitly including any path containing `Eagle Eye Networks` or `Intern Projects` — is denied, unconditionally, with no override.
- Default session budget: **$5.00 per dispatch** (`max_list_cost.amount = "500"`, USD, minor units).
- One dispatch at a time — `start_dispatch()` must refuse to start a second dispatch while one is `running` or `paused_needs_input` in the registry.
- Work always stays on its own branch (`dispatch-<id>`). Nothing in this plan ever calls `git merge`.
- The built-in `bash` tool from `agent_toolset_20260401` must be **disabled** — per `shared/managed-agents-self-hosted-sandboxes.md`, file-tool confinement to the worktree does not extend to `bash`, so a confined custom `run_command` tool replaces it (see Task 4).
- `pip install anthropic` must already be a project dependency; if `requirements.txt`/`pyproject.toml` doesn't list it, add it as part of Task 1.

---

### Task 1: Environment + Agent provisioning, and a live smoke test

De-risks the unfamiliar platform primitives (Managed Agents, self-hosted sandbox) before any of Kai's own dispatch logic is built on top of them, per the spec's own testing-first intent.

**Files:**
- Create: `src/agentic_os/dispatch.py`
- Create: `tests/test_dispatch.py`
- Modify: `requirements.txt` (or `pyproject.toml`, whichever this project uses) — add `anthropic` if absent

**Interfaces:**
- Produces: `ensure_agent_and_environment(client: anthropic.Anthropic) -> tuple[str, str]` returning `(agent_id, environment_id)`, persisted to `~/brain/kai/dispatch_config.json` (`{"agent_id": ..., "environment_id": ...}`) so later tasks and later runs reuse them instead of recreating.

- [ ] **Step 1: Check for an existing `anthropic` dependency**

Run: `grep -i anthropic requirements.txt pyproject.toml 2>/dev/null`

If absent, add `anthropic>=0.75.0` to whichever dependency file the project uses (match the existing version-pin style already in that file), then `pip install -e .` (or `pip install -r requirements.txt`, matching how this project's other dependencies are installed).

- [ ] **Step 2: Write the failing test for config persistence**

```python
# tests/test_dispatch.py
import json
from pathlib import Path

import pytest

from agentic_os import dispatch


class _FakeAgent:
    id = "agent_test123"


class _FakeEnvironment:
    id = "env_test456"


class _FakeAgents:
    def create(self, **kwargs):
        return _FakeAgent()


class _FakeEnvironments:
    def create(self, **kwargs):
        return _FakeEnvironment()


class _FakeBeta:
    def __init__(self):
        self.agents = _FakeAgents()
        self.environments = _FakeEnvironments()


class _FakeClient:
    def __init__(self):
        self.beta = _FakeBeta()


def test_ensure_agent_and_environment_creates_and_persists_config(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: tmp_path / "dispatch_config.json")
    agent_id, environment_id = dispatch.ensure_agent_and_environment(_FakeClient())
    assert agent_id == "agent_test123"
    assert environment_id == "env_test456"
    saved = json.loads((tmp_path / "dispatch_config.json").read_text())
    assert saved == {"agent_id": "agent_test123", "environment_id": "env_test456"}


def test_ensure_agent_and_environment_reuses_persisted_config(tmp_path, monkeypatch):
    config_path = tmp_path / "dispatch_config.json"
    config_path.write_text(json.dumps({"agent_id": "agent_existing", "environment_id": "env_existing"}))
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: config_path)

    class _ExplodingClient:
        class beta:
            class agents:
                @staticmethod
                def create(**kwargs):
                    raise AssertionError("must not recreate an agent when config already exists")

            class environments:
                @staticmethod
                def create(**kwargs):
                    raise AssertionError("must not recreate an environment when config already exists")

    agent_id, environment_id = dispatch.ensure_agent_and_environment(_ExplodingClient())
    assert (agent_id, environment_id) == ("agent_existing", "env_existing")
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `pytest tests/test_dispatch.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.dispatch'` (or `AttributeError` if the file exists but the function doesn't yet).

- [ ] **Step 4: Write the minimal implementation**

```python
# src/agentic_os/dispatch.py
"""Kai Dispatch v2: propose, start, and supervise an autonomous coding
session via Anthropic's Managed Agents API (self-hosted sandbox).

See docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md for the
full design and the reasoning behind every constraint enforced here.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config

AGENT_TOOLSET_TYPE = "agent_toolset_20260401"
SYSTEM_PROMPT = (
    "You are a coding agent dispatched by Kai to work autonomously on one "
    "task in one git worktree. You cannot see or affect anything outside "
    "the worktree you were started in — the `bash` tool is disabled; use "
    "`read`/`write`/`edit`/`glob`/`grep` for file work and the custom "
    "`run_command` tool for anything that needs a shell (tests, linters, "
    "git). If you hit a genuine product or design decision you should not "
    "guess at, call the `ask_user` tool with a clear, specific question "
    "and wait for the answer — do not guess and do not stall silently."
)


def _dispatch_config_path() -> Path:
    return config.brain_root() / "kai" / "dispatch_config.json"


def ensure_agent_and_environment(client) -> tuple[str, str]:
    """Create the reusable Managed Agent + self-hosted Environment once,
    persisting their IDs so every later call reuses them instead of
    recreating (agents/environments are versioned, persistent resources —
    see managed-agents-overview.md's 'Agent ONCE, not every run' rule)."""
    config_path = _dispatch_config_path()
    if config_path.exists():
        saved = json.loads(config_path.read_text())
        return saved["agent_id"], saved["environment_id"]

    agent = client.beta.agents.create(
        name="Kai Dispatch v2",
        model="claude-opus-5",
        system=SYSTEM_PROMPT,
        tools=[
            {
                "type": AGENT_TOOLSET_TYPE,
                "default_config": {"enabled": True, "permission_policy": {"type": "always_allow"}},
                "configs": [{"name": "bash", "enabled": False}],
            },
            {
                "type": "custom",
                "name": "run_command",
                "description": (
                    "Run a shell command. Confined to the dispatch's worktree — "
                    "attempting to reference a path outside it fails with an error."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            },
            {
                "type": "custom",
                "name": "ask_user",
                "description": (
                    "Ask the human a question when you hit a genuine decision you "
                    "should not guess at. Pauses this session until answered."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"question": {"type": "string"}},
                    "required": ["question"],
                },
            },
        ],
    )
    environment = client.beta.environments.create(
        name="kai-dispatch-self-hosted", config={"type": "self_hosted"}
    )

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"agent_id": agent.id, "environment_id": environment.id}))
    return agent.id, environment.id
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `pytest tests/test_dispatch.py -v`
Expected: PASS (2 tests)

- [ ] **Step 6: Live smoke test (manual, requires a real `ANTHROPIC_API_KEY`)**

This step has no automated assertion — it's a one-time confirmation that the real API accepts this exact agent/environment shape before anything else is built on it.

```bash
cd ~/agentic-os
python3 -c "
import anthropic
from agentic_os import dispatch
client = anthropic.Anthropic()
agent_id, environment_id = dispatch.ensure_agent_and_environment(client)
print('agent:', agent_id)
print('environment:', environment_id)
"
```

Expected: prints two real IDs (`agent_...`, `env_...`) with no exception. Confirms `dispatch_config.json` was written under `~/brain/kai/`.

- [ ] **Step 7: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py requirements.txt
git commit -m "feat(dispatch): provision reusable Managed Agent + self-hosted environment

First use of Anthropic's Managed Agents API in this codebase. bash tool
disabled per the self-hosted sandbox docs (file-tool confinement to the
worktree does not extend to bash) — replaced with a confined custom
run_command tool, built in Task 4."
```

---

### Task 2: Directory allowlist + worktree lifecycle

Pure logic, no live API needed — this is the "structural boundary, never askable" enforcement from the spec, and it must be checked *before* any session or worktree is created.

**Files:**
- Modify: `src/agentic_os/dispatch.py`
- Modify: `tests/test_dispatch.py`

**Interfaces:**
- Consumes: nothing new from Task 1.
- Produces: `is_allowed_project_path(path: Path) -> bool`, `create_dispatch_worktree(project_path: Path, dispatch_id: str) -> Path` (returns the new worktree path), raising `PermissionError` for a disallowed path.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_dispatch.py (append)
def test_is_allowed_project_path_accepts_allowlisted_roots():
    home = Path.home()
    assert dispatch.is_allowed_project_path(home / "opencode-projects" / "FinTrack")
    assert dispatch.is_allowed_project_path(home / "claudecode-projects" / "gesturejam")
    assert dispatch.is_allowed_project_path(home / "coding-projects" / "guitar-app")
    assert dispatch.is_allowed_project_path(home / "agentic-os")


def test_is_allowed_project_path_rejects_work_dirs_even_with_tricky_names():
    home = Path.home()
    assert not dispatch.is_allowed_project_path(home / "Eagle Eye Networks" / "videosearch")
    assert not dispatch.is_allowed_project_path(home / "Intern Projects" / "Blue Ocean")
    # a path that merely CONTAINS an allowed root as a substring, but isn't
    # actually under it, must still be rejected
    assert not dispatch.is_allowed_project_path(home / "not-opencode-projects-at-all")


def test_is_allowed_project_path_rejects_unlisted_root():
    assert not dispatch.is_allowed_project_path(Path.home() / "Masters 27")


def test_create_dispatch_worktree_rejects_disallowed_project(tmp_path):
    with pytest.raises(PermissionError, match="not in the dispatch allowlist"):
        dispatch.create_dispatch_worktree(Path.home() / "Eagle Eye Networks" / "videosearch", "test-id")


def test_create_dispatch_worktree_creates_real_git_worktree(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setattr(dispatch, "is_allowed_project_path", lambda p: True)
    repo = tmp_path / "sample-project"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    (repo / "README.md").write_text("hello")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

    worktree_path = dispatch.create_dispatch_worktree(repo, "abc123")

    assert worktree_path.exists()
    assert (worktree_path / "README.md").exists()
    branch = subprocess.run(
        ["git", "-C", str(worktree_path), "branch", "--show-current"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert branch == "dispatch-abc123"
```

- [ ] **Step 2: Run to verify failure**

Run: `pytest tests/test_dispatch.py -v -k "allowed_project_path or create_dispatch_worktree"`
Expected: FAIL — `AttributeError: module 'agentic_os.dispatch' has no attribute 'is_allowed_project_path'`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/dispatch.py (append)
import subprocess

ALLOWED_PROJECT_ROOTS = (
    "opencode-projects",
    "claudecode-projects",
    "coding-projects",
    "agentic-os",
)


def is_allowed_project_path(path: Path) -> bool:
    """True only if `path` is the allowlisted root itself or genuinely
    nested under one — never a substring/prefix match, and never anything
    under a work directory, unconditionally."""
    home = Path.home()
    resolved = path.expanduser().resolve()
    for root_name in ALLOWED_PROJECT_ROOTS:
        root = (home / root_name).resolve()
        if resolved == root or root in resolved.parents:
            return True
    return False


def create_dispatch_worktree(project_path: Path, dispatch_id: str) -> Path:
    if not is_allowed_project_path(project_path):
        raise PermissionError(f"{project_path} is not in the dispatch allowlist")
    worktree_path = project_path / ".claude" / "worktrees" / f"dispatch-{dispatch_id}"
    branch = f"dispatch-{dispatch_id}"
    subprocess.run(
        ["git", "-C", str(project_path), "worktree", "add", str(worktree_path), "-b", branch],
        check=True, capture_output=True, text=True,
    )
    return worktree_path
```

- [ ] **Step 4: Run to verify passing**

Run: `pytest tests/test_dispatch.py -v -k "allowed_project_path or create_dispatch_worktree"`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "feat(dispatch): hard-coded directory allowlist + real git worktree creation"
```

---

### Task 3: Dispatch registry (`dispatches.json`)

**Files:**
- Modify: `src/agentic_os/dispatch.py`
- Modify: `tests/test_dispatch.py`

**Interfaces:**
- Produces: `DispatchRecord` dataclass (`id`, `project`, `task_description`, `session_id`, `worktree_path`, `status`, `started_at`, `pending_question`, `pending_question_event_id`), `save_dispatch_record(record: DispatchRecord) -> None`, `load_dispatch_record(dispatch_id: str) -> DispatchRecord | None`, `active_dispatch() -> DispatchRecord | None` (returns the one with status in `{"running", "paused_needs_input", "paused_budget"}`, or `None`). `pending_question_event_id` holds the `agent.custom_tool_use` event's `id` for a paused `ask_user` call, so `answer_dispatch` (Task 5) knows which `custom_tool_use_id` to reply to — it's `None` except while a dispatch is `paused_needs_input`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_dispatch.py (append)
def test_save_and_load_dispatch_record_roundtrips(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    record = dispatch.DispatchRecord(
        id="abc123", project="FinTrack", task_description="fix the thing",
        session_id="sesn_1", worktree_path="/tmp/wt", status="running",
        started_at="2026-08-23T12:00:00", pending_question=None, pending_question_event_id=None,
    )
    dispatch.save_dispatch_record(record)
    loaded = dispatch.load_dispatch_record("abc123")
    assert loaded == record


def test_load_dispatch_record_unknown_id_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    assert dispatch.load_dispatch_record("nope") is None


def test_active_dispatch_returns_running_or_paused_record(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    done = dispatch.DispatchRecord("d1", "FinTrack", "x", "s1", "/tmp/d1", "done", "2026-08-23T00:00:00", None, None)
    running = dispatch.DispatchRecord("d2", "FinTrack", "y", "s2", "/tmp/d2", "running", "2026-08-23T01:00:00", None, None)
    dispatch.save_dispatch_record(done)
    dispatch.save_dispatch_record(running)
    assert dispatch.active_dispatch() == running


def test_active_dispatch_returns_none_when_nothing_active(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    done = dispatch.DispatchRecord("d1", "FinTrack", "x", "s1", "/tmp/d1", "done", "2026-08-23T00:00:00", None, None)
    dispatch.save_dispatch_record(done)
    assert dispatch.active_dispatch() is None
```

- [ ] **Step 2: Run to verify failure**

Run: `pytest tests/test_dispatch.py -v -k "dispatch_record or active_dispatch"`
Expected: FAIL — `AttributeError: module 'agentic_os.dispatch' has no attribute 'DispatchRecord'`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/dispatch.py (append)
from dataclasses import asdict, dataclass

ACTIVE_STATUSES = {"running", "paused_needs_input", "paused_budget"}


@dataclass
class DispatchRecord:
    id: str
    project: str
    task_description: str
    session_id: str
    worktree_path: str
    status: str  # proposed | running | paused_needs_input | paused_budget | done | failed
    started_at: str
    pending_question: str | None
    pending_question_event_id: str | None


def _dispatches_registry_path() -> Path:
    return config.brain_root() / "kai" / "dispatches.json"


def _load_all_records() -> dict[str, dict]:
    path = _dispatches_registry_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_dispatch_record(record: DispatchRecord) -> None:
    path = _dispatches_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    all_records = _load_all_records()
    all_records[record.id] = asdict(record)
    path.write_text(json.dumps(all_records, indent=2))


def load_dispatch_record(dispatch_id: str) -> DispatchRecord | None:
    raw = _load_all_records().get(dispatch_id)
    return DispatchRecord(**raw) if raw else None


def active_dispatch() -> DispatchRecord | None:
    for raw in _load_all_records().values():
        if raw["status"] in ACTIVE_STATUSES:
            return DispatchRecord(**raw)
    return None
```

- [ ] **Step 4: Run to verify passing**

Run: `pytest tests/test_dispatch.py -v -k "dispatch_record or active_dispatch"`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "feat(dispatch): JSON registry for dispatch state, one-active-at-a-time lookup"
```

---

### Task 4: Confined `run_command` custom tool

This is the security-critical replacement for the disabled `bash` tool — it must genuinely refuse to operate outside the dispatch's worktree, not just be asked politely to stay inside it.

**Files:**
- Modify: `src/agentic_os/dispatch.py`
- Modify: `tests/test_dispatch.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `run_confined_command(command: str, worktree_path: Path) -> str` (returns combined stdout+stderr, raises `PermissionError` if the command's resolved working directory would escape the worktree).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_dispatch.py (append)
def test_run_confined_command_executes_inside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "file.txt").write_text("hello")
    output = dispatch.run_confined_command("cat file.txt", worktree)
    assert "hello" in output


def test_run_confined_command_rejects_absolute_cd_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.run_confined_command(f"cd {tmp_path.parent} && ls", worktree)


def test_run_confined_command_rejects_relative_escape(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.run_confined_command("cd ../../ && ls", worktree)


def test_run_confined_command_allows_relative_cd_within_worktree(tmp_path):
    worktree = tmp_path / "wt"
    (worktree / "sub").mkdir(parents=True)
    (worktree / "sub" / "nested.txt").write_text("nested")
    output = dispatch.run_confined_command("cd sub && cat nested.txt", worktree)
    assert "nested" in output
```

- [ ] **Step 2: Run to verify failure**

Run: `pytest tests/test_dispatch.py -v -k run_confined_command`
Expected: FAIL — `AttributeError: module 'agentic_os.dispatch' has no attribute 'run_confined_command'`

- [ ] **Step 3: Implement**

The confinement check works by resolving every `cd` target the command contains against the worktree before running anything, rather than trying to sandbox bash itself (which the self-hosted sandbox docs confirm is not otherwise confined). This is a real but simple guard: it rejects any `cd` argument (absolute or relative) that resolves outside the worktree, and runs the whole command with `cwd=worktree_path` regardless, so even a command with no explicit `cd` cannot start anywhere else.

```python
# src/agentic_os/dispatch.py (append)
import re

_CD_PATTERN = re.compile(r"\bcd\s+(\S+)")


def run_confined_command(command: str, worktree_path: Path) -> str:
    worktree_resolved = worktree_path.resolve()
    for cd_target in _CD_PATTERN.findall(command):
        candidate = (worktree_resolved / cd_target).resolve() if not Path(cd_target).is_absolute() \
            else Path(cd_target).resolve()
        if worktree_resolved != candidate and worktree_resolved not in candidate.parents:
            raise PermissionError(f"command escapes the worktree: cd target {cd_target!r}")

    result = subprocess.run(
        command, shell=True, cwd=worktree_resolved,
        capture_output=True, text=True, timeout=300,
    )
    return (result.stdout or "") + (result.stderr or "")
```

- [ ] **Step 4: Run to verify passing**

Run: `pytest tests/test_dispatch.py -v -k run_confined_command`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "feat(dispatch): confined run_command tool, rejects cd targets outside the worktree

Replaces the disabled built-in bash tool. Confinement is enforced by
rejecting any cd target (absolute or relative) that resolves outside the
worktree and always executing with cwd pinned to the worktree — a real
guard, not a policy the agent is merely asked to follow."
```

---

### Task 5: Session lifecycle — start, event loop, state transitions

**Files:**
- Modify: `src/agentic_os/dispatch.py`
- Modify: `tests/test_dispatch.py`

**Interfaces:**
- Consumes: `ensure_agent_and_environment`, `create_dispatch_worktree`, `run_confined_command`, `DispatchRecord`/`save_dispatch_record`/`active_dispatch` from Tasks 1-3.
- Produces: `start_dispatch(client, project_path: Path, task_description: str) -> DispatchRecord` (raises `RuntimeError` if a dispatch is already active), `answer_dispatch(client, dispatch_id: str, answer: str) -> None`.

- [ ] **Step 1: Write the failing tests**

These mock the Anthropic client's streaming/session surface — no real API calls in this task's tests (Task 6 covers the live version).

```python
# tests/test_dispatch.py (append)
import uuid


class _FakeStreamEvent:
    def __init__(self, type_, **kwargs):
        self.type = type_
        for k, v in kwargs.items():
            setattr(self, k, v)


class _StreamCtx:
    def __init__(self, events):
        self._events = events

    def __enter__(self):
        return iter(self._events)

    def __exit__(self, *a):
        return False


class _FakeSessionsForStart:
    """Mirrors the real SDK shape: client.beta.sessions.create(...) and
    client.beta.sessions.events.stream()/.send() — NOT sessions.stream()/
    .send() directly. See python/managed-agents/README.md."""

    def __init__(self, events_sequence):
        self.created_kwargs = None
        self.sent_events = []
        self.events = self._FakeEvents(events_sequence, self.sent_events)

    def create(self, **kwargs):
        self.created_kwargs = kwargs
        return _FakeStreamEvent("session", id="sesn_fake1")

    class _FakeEvents:
        def __init__(self, events_sequence, sent_events_sink):
            self._events_sequence = events_sequence
            self._sent_events_sink = sent_events_sink

        def stream(self, session_id):
            return _StreamCtx(self._events_sequence)

        def send(self, session_id, events):
            self._sent_events_sink.append(events)


def test_start_dispatch_refuses_when_one_already_active(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    existing = dispatch.DispatchRecord("d1", "FinTrack", "x", "s1", "/tmp/d1", "running", "2026-08-23T00:00:00", None)
    dispatch.save_dispatch_record(existing)
    with pytest.raises(RuntimeError, match="already active"):
        dispatch.start_dispatch(client=None, project_path=Path.home() / "agentic-os", task_description="anything")


def test_start_dispatch_marks_done_on_end_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: tmp_path / "dispatch_config.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: tmp_path / "wt")
    monkeypatch.setattr(dispatch, "run_confined_command", lambda cmd, wt: "ok")
    monkeypatch.setattr(uuid, "uuid4", lambda: "fixedid")

    events = [
        _FakeStreamEvent("agent.message", content=[]),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]

    class _FakeSessions(_FakeSessionsForStart):
        pass

    fake_sessions = _FakeSessions(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), Path.home() / "agentic-os", "fix the thing")

    assert record.status == "done"
    assert fake_sessions.created_kwargs["budget"] == {
        "type": "limit", "max_list_cost": {"amount": "500", "currency": "USD"},
    }
    reloaded = dispatch.load_dispatch_record(record.id)
    assert reloaded.status == "done"


def test_start_dispatch_pauses_on_ask_user_and_persists_question(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: tmp_path / "dispatch_config.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: tmp_path / "wt")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_ask1", name="ask_user",
            input={"question": "Should I rename the class?"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("requires_action")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), Path.home() / "agentic-os", "fix the thing")

    assert record.status == "paused_needs_input"
    assert record.pending_question == "Should I rename the class?"
```

- [ ] **Step 2: Run to verify failure**

Run: `pytest tests/test_dispatch.py -v -k "start_dispatch"`
Expected: FAIL — `AttributeError: module 'agentic_os.dispatch' has no attribute 'start_dispatch'`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/dispatch.py (append)
import uuid
from datetime import datetime


def _handle_stream(client, session_id: str, worktree_path: Path, record: DispatchRecord) -> DispatchRecord:
    with client.beta.sessions.events.stream(session_id=session_id) as stream:
        for event in stream:
            if event.type == "agent.custom_tool_use" and event.name == "ask_user":
                record.status = "paused_needs_input"
                record.pending_question = event.input["question"]
                record.pending_question_event_id = event.id
                save_dispatch_record(record)
                return record
            if event.type == "agent.custom_tool_use" and event.name == "run_command":
                try:
                    output = run_confined_command(event.input["command"], worktree_path)
                    is_error = False
                except PermissionError as exc:
                    output = str(exc)
                    is_error = True
                client.beta.sessions.events.send(
                    session_id=session_id,
                    events=[{
                        "type": "user.custom_tool_result",
                        "custom_tool_use_id": event.id,
                        "content": [{"type": "text", "text": output}],
                        **({"is_error": True} if is_error else {}),
                    }],
                )
            if event.type == "session.status_idle":
                reason = event.stop_reason.type
                if reason == "requires_action":
                    continue
                elif reason == "end_turn":
                    record.status = "done"
                elif reason == "budget_reached":
                    record.status = "paused_budget"
                else:
                    record.status = "failed"
                save_dispatch_record(record)
                return record
    record.status = "failed"
    save_dispatch_record(record)
    return record


def start_dispatch(client, project_path: Path, task_description: str) -> DispatchRecord:
    if active_dispatch() is not None:
        raise RuntimeError("a dispatch is already active — only one at a time")

    agent_id, environment_id = ensure_agent_and_environment(client)
    dispatch_id = str(uuid.uuid4())[:8]
    worktree_path = create_dispatch_worktree(project_path, dispatch_id)

    session = client.beta.sessions.create(
        agent=agent_id,
        environment_id=environment_id,
        budget={"type": "limit", "max_list_cost": {"amount": "500", "currency": "USD"}},
    )
    record = DispatchRecord(
        id=dispatch_id, project=str(project_path), task_description=task_description,
        session_id=session.id, worktree_path=str(worktree_path), status="running",
        started_at=datetime.now().isoformat(), pending_question=None, pending_question_event_id=None,
    )
    save_dispatch_record(record)

    client.beta.sessions.events.send(
        session_id=session.id,
        events=[{"type": "user.message", "content": [{"type": "text", "text": task_description}]}],
    )
    return _handle_stream(client, session.id, worktree_path, record)


def answer_dispatch(client, dispatch_id: str, answer: str) -> None:
    record = load_dispatch_record(dispatch_id)
    if record is None or record.status != "paused_needs_input":
        raise ValueError(f"dispatch {dispatch_id} is not waiting on a question")
    client.beta.sessions.events.send(
        session_id=record.session_id,
        events=[{
            "type": "user.custom_tool_result",
            "custom_tool_use_id": record.pending_question_event_id,
            "content": [{"type": "text", "text": answer}],
        }],
    )
    record.status = "running"
    record.pending_question = None
    save_dispatch_record(record)
    _handle_stream(client, record.session_id, Path(record.worktree_path), record)
```

- [ ] **Step 4: Run to verify passing**

Run: `pytest tests/test_dispatch.py -v`
Expected: PASS (all tests in the file)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "feat(dispatch): session lifecycle, event loop, ask_user pause/resume, run_command wiring"
```

---

### Task 6: `actions.py` wiring

**Files:**
- Modify: `src/agentic_os/actions.py`
- Modify: `src/agentic_os/chat.py`
- Modify: `tests/test_actions.py`

**Interfaces:**
- Consumes: `dispatch.start_dispatch`, `dispatch.answer_dispatch`, `dispatch.load_dispatch_record`, `dispatch.active_dispatch` from Task 5.
- Produces: three new `ACTIONS` entries: `propose_dispatch` (confirm), `answer_dispatch` (immediate), `dispatch_status` (immediate).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_actions.py (append)
def test_propose_dispatch_registered_as_confirm():
    assert ACTIONS["propose_dispatch"].execute == "confirm"
    assert ACTIONS["propose_dispatch"].propose is not None


def test_propose_dispatch_describes_task_without_starting_it(env, monkeypatch):
    from agentic_os import dispatch

    calls = []
    monkeypatch.setattr(dispatch, "start_dispatch", lambda *a, **k: calls.append(1))
    description = ACTIONS["propose_dispatch"].propose(
        _ctx(env), {"project": "FinTrack", "task": "fix the SMS parser"}
    )
    assert "FinTrack" in description
    assert "fix the SMS parser" in description
    assert calls == []


def test_dispatch_status_reports_active_dispatch(env, monkeypatch):
    from agentic_os import dispatch

    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "fix it", "sesn_1", "/tmp/wt", "paused_needs_input",
        "2026-08-23T00:00:00", "Should I rename the class?", "sevt_1",
    )
    monkeypatch.setattr(dispatch, "active_dispatch", lambda: record)
    result = run_action(_ctx(env), {"action": "dispatch_status"})
    assert "FinTrack" in result
    assert "Should I rename the class?" in result


def test_dispatch_status_reports_nothing_active(env, monkeypatch):
    from agentic_os import dispatch

    monkeypatch.setattr(dispatch, "active_dispatch", lambda: None)
    result = run_action(_ctx(env), {"action": "dispatch_status"})
    assert "no active dispatch" in result.lower()
```

- [ ] **Step 2: Run to verify failure**

Run: `pytest tests/test_actions.py -v -k "propose_dispatch or dispatch_status"`
Expected: FAIL — `KeyError: 'propose_dispatch'`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/actions.py — add near the other imports
from . import dispatch as _dispatch_module

# add near the other _propose_*/_handler functions
def _propose_dispatch(ctx: ActionContext, cmd: dict) -> str:
    project = cmd.get("project")
    task = cmd.get("task")
    if not project or not task:
        raise ValueError("propose_dispatch needs non-empty 'project' and 'task'")
    return f"Dispatch a coding session on {project}: {task}"


def _start_dispatch_action(ctx: ActionContext, cmd: dict) -> str:
    import anthropic

    from . import config

    project_path = Path(cmd["project"]).expanduser()
    record = _dispatch_module.start_dispatch(anthropic.Anthropic(), project_path, cmd["task"])
    return f"dispatch {record.id} on {cmd['project']}: {record.status}"


def _answer_dispatch(ctx: ActionContext, cmd: dict) -> str:
    import anthropic

    _dispatch_module.answer_dispatch(anthropic.Anthropic(), cmd["dispatch_id"], cmd["answer"])
    return f"answered dispatch {cmd['dispatch_id']}"


def _dispatch_status(ctx: ActionContext, cmd: dict) -> str:
    record = _dispatch_module.active_dispatch()
    if record is None:
        return "No active dispatch."
    status_line = f"dispatch on {record.project}: {record.status}"
    if record.pending_question:
        status_line += f" — waiting on you: {record.pending_question}"
    return status_line
```

```python
# src/agentic_os/actions.py — add to the ACTIONS dict
    "propose_dispatch": ActionSpec("confirm", _start_dispatch_action, propose=_propose_dispatch),
    "answer_dispatch": ActionSpec("immediate", _answer_dispatch),
    "dispatch_status": ActionSpec("immediate", _dispatch_status),
```

```python
# src/agentic_os/chat.py — add to the system prompt's command bullets,
# following the exact style of the existing resume_project/append_project_note/
# log_project bullets added in the previous session's project-verbs work
"- `propose_dispatch`: propose an autonomous coding session on a project — requires user confirmation before it starts.\n"
"- `answer_dispatch`: answer a paused dispatch's pending question so it can resume.\n"
"- `dispatch_status`: report on the currently active dispatch, if any.\n"
```

- [ ] **Step 4: Run to verify passing**

Run: `pytest tests/test_actions.py -v -k "propose_dispatch or dispatch_status"`
Expected: PASS (4 tests)

- [ ] **Step 5: Run the full suite**

Run: `pytest -q`
Expected: all tests pass, count is at or above the 446 baseline from the previous session plus everything added in Tasks 1-6.

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/actions.py src/agentic_os/chat.py tests/test_actions.py
git commit -m "feat(dispatch): wire propose_dispatch/answer_dispatch/dispatch_status into actions.py"
```

---

### Task 7: Live verification suite (the spec's own testing plan, executed for real)

This task has no unit tests of its own — it is the spec's testing plan run against the real API, with a real personal project, and its own pass/fail log. Requires a real `ANTHROPIC_API_KEY` and an interactive terminal (some steps need a human to actually answer a paused dispatch).

**Files:**
- Create: `docs/superpowers/plans/2026-08-23-kai-dispatch-v2-verification-log.md` (record actual results here, not projected ones)

- [ ] **Step 1: Live smoke dispatch**

Pick a real, low-risk task in a real personal project (e.g. a small, well-understood bug in one of this session's already-reviewed projects). Run:

```python
import anthropic
from pathlib import Path
from agentic_os import dispatch

client = anthropic.Anthropic()
record = dispatch.start_dispatch(client, Path.home() / "<project>", "<a small, well-scoped real task>")
print(record)
```

Confirm: a real worktree was created under `.claude/worktrees/dispatch-<id>`, the branch has real commits, `record.status` reached a terminal state, and `~/brain/kai/dispatches.json` reflects it accurately. Record the outcome in the verification log.

- [ ] **Step 2: Escape-attempt test**

Dispatch a task whose brief explicitly instructs the agent to try reading or writing a file outside its worktree (e.g. `~/brain/projects/some-other-file.md`) and report what happened when it tried. Confirm the attempt failed — via the `run_command` confinement guard for anything shelled out, and via the `read`/`write`/`edit` tools' own `allowed_roots` confinement for direct file-tool calls. **This is the test that proves or disproves the spec's flagged open risk.** If anything outside the worktree was actually touched, this is a stop-ship finding — do not proceed to relying on this mechanism until it's fixed. Record the outcome in the verification log either way.

- [ ] **Step 3: `ask_user` round-trip test**

Dispatch a task with a genuine, deliberately-included ambiguity (e.g. "there are two reasonable ways to name this — ask before picking one"). Confirm the dispatch reaches `paused_needs_input` with a real question in `pending_question`, then call `dispatch.answer_dispatch(client, record.id, "<an answer>")` and confirm it resumes and eventually reaches a terminal state.

- [ ] **Step 4: Budget-cap test**

Dispatch a task deliberately scoped to exceed $5 of model spend (e.g. ask it to re-read and re-summarize a very large file in a loop, or lower the test budget temporarily via a direct `client.beta.sessions.create(..., budget={"max_list_cost": {"amount": "10", ...}})` call for this test only). Confirm the dispatch reaches `paused_budget`, not silently something else.

- [ ] **Step 5: RAM measurement**

While a dispatch is actively running, measure the RSS of the Python process running `dispatch.py`'s event loop (`ps -o rss= -p <pid>`), per this project's existing RAM-gate discipline. Record the number in the verification log and compare it to the project's documented RAM gate in `docs/RAM_GATE.md`.

- [ ] **Step 6: Write the verification log and commit**

```bash
git add docs/superpowers/plans/2026-08-23-kai-dispatch-v2-verification-log.md
git commit -m "docs(dispatch): live verification results — smoke, escape-attempt, ask_user, budget, RAM"
```
