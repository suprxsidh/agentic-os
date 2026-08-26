# Kai Dispatch v2 Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps
> use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring branch `kai-dispatch-v2` from "NOT READY TO MERGE" (per the 2026-08-23
whole-branch review) to mergeable, by fixing the 2 Critical findings and the 4 Important
findings the user has explicitly put in scope, plus a determinism bug and 3 missing test
branches, then re-scoping the deferred live-verification plan's language to match.

**Architecture:** This plan makes one deliberate architecture deviation from the spec: C1
(the missing file-tool executor) is fixed by **dropping the platform's built-in
`agent_toolset_20260401` file-tool family entirely** and reimplementing `read`/`write`/
`edit`/`glob`/`grep` as custom tools — the same mechanism the existing `run_command` custom
tool already uses — executed through the *same* proven Seatbelt (`sandbox-exec`)
confinement `run_confined_command()` provides. The spec's original design called for a
separate local `EnvironmentWorker` subprocess polling a distinct work queue (keyed by
`ANTHROPIC_ENVIRONMENT_KEY`) to service the built-in file tools — that subprocess was never
built, and nothing in this branch's 10 commits ever creates one. Rather than build it now,
this plan collapses the design to **one confinement mechanism for every tool the agent can
call**, not two differently-trusted ones. Task 1 updates the spec doc's text to match. The
rest of this plan fixes: C2 (start_dispatch has no crash-safety, so any exception after the
one-dispatch lock is taken wedges it forever), I6 (the registry has no atomicity or
corrupt-JSON handling), I7 (dispatch worktrees/branches/tmp-dirs are never torn down), a new
`cancel_dispatch` verb, I3+I4 (two real Seatbelt-allowlist gaps: uv-managed Python and
`~/go/bin`/`~/.bun/bin` reads, `~/.npm/_cacache` writes), a set-literal determinism bug, 3
new test branches, and the Task 7 live-verification doc's stale built-in-file-tool language.

**Explicitly OUT of scope (parked, not touched by this plan):** I1 (no allowlist re-check on
the `answer_dispatch` resume path), I2 (synchronous event loop instead of a background
thread; `digest.py`/`noticer.py`/`board.py` push-notification wiring), I5 (no size cap on
`run_confined_command`'s stdout+stderr), I8 (`dispatch_config.json` never invalidated — see
the operational note in Task 2), I9 (`propose_dispatch` never resolves the project name or
checks the allowlist before showing a confirmation). None of these are touched here — do not
assume they are silently included.

**Tech Stack:** Python (existing `agentic-os` codebase), `anthropic` SDK (Managed Agents
beta), pytest (existing fixtures/fakes in `tests/test_dispatch.py`/`tests/test_actions.py`),
macOS Seatbelt (`sandbox-exec`).

**Spec:** `docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md` — Task 1 below edits
it to reflect the C1 deviation described above; read it (and Task 1's diff) before any other
task.

## Global Constraints

- Directory allowlist: only paths under `~/opencode-projects`, `~/claudecode-projects`,
  `~/coding-projects`, `~/agentic-os` may ever be dispatched against (`ALLOWED_PROJECT_ROOTS`
  in `dispatch.py`) — no task in this plan changes this list.
- Work/EEN directories are permanently denied, unconditionally — no task in this plan
  touches the denylist logic in a way that could weaken this.
- One dispatch at a time (`ACTIVE_STATUSES`) — the new `cancel_dispatch` verb frees the lock
  by leaving the `"cancelled"` status out of `ACTIVE_STATUSES`, it never bypasses the check.
- $5 default budget cap (`start_dispatch`'s `budget={"type": "limit", "max_list_cost":
  {"amount": "500", "currency": "USD"}}`) — unchanged by this plan.
- Nothing is ever auto-merged — no task in this plan calls `git merge`.
- Every tool call the agent can make must go through the Seatbelt-confined
  `run_confined_command()` path — no task in this plan introduces a second confinement
  mechanism.
- Existing test conventions (from `tests/test_dispatch.py`/`tests/test_actions.py`) are
  reused as-is: fake SDK doubles that mirror `client.beta.sessions.create()` /
  `client.beta.sessions.events.stream()`/`.send()`, `monkeypatch.setattr(dispatch,
  "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")` to fake the registry,
  real (unmocked) `sandbox-exec` calls in `run_confined_command` tests with `Path.home`
  monkeypatched via `classmethod(lambda cls: fake_home)` for isolation, and the `env`
  fixture / `_ctx()` helper in `test_actions.py`.

---

### Task 1: Update the design spec to describe custom-tool confinement

The spec's Architecture, Components, and Security-model sections still describe the
`EnvironmentWorker` subprocess design that was never built. This task corrects the spec's
own text before any code changes, so the spec and the code agree once Task 2 lands.

**Files:**
- Modify: `docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md:31` (Backend decision
  row), `:37-68` (Architecture diagram), `:84` (Components bullet), `:94-104` (Security
  model item 1)

**Interfaces:** None — doc-only, no code produced or consumed.

- [ ] **Step 1: Edit the Backend decision row (line 31)**

Replace:
```
| Backend | Anthropic Managed Agents API, self-hosted sandbox (`EnvironmentWorker` running locally against a real worktree) — not the `claude` CLI directly, not opencode/ox-alpha. |
```
With:
```
| Backend | Anthropic Managed Agents API, self-hosted sandbox — `dispatch.py` itself executes every tool call (custom `run_command` plus custom `read`/`write`/`edit`/`glob`/`grep`) via macOS Seatbelt (`sandbox-exec`), not a separate `EnvironmentWorker` subprocess polling a work queue; not the `claude` CLI directly, not opencode/ox-alpha. |
```

- [ ] **Step 2: Edit the Architecture diagram (lines 37-68)**

Replace the `dispatch.py: start_dispatch()` block and the event-loop block:
```
  dispatch.py: start_dispatch()
        │
        ├─ git worktree add <project>/.claude/worktrees/dispatch-<id> -b dispatch-<id>
        ├─ ensure Managed Agent config exists (create once, reuse stored ID)
        ├─ sessions.create(agent=<id>, environment=self_hosted, budget={...})
        ├─ spawn local EnvironmentWorker subprocess, workdir=<worktree path>
        ├─ open SSE event stream (before sending the kickoff message)
        └─ send user.message with the task brief
        │
        ▼
  Background event-loop thread (lives for the dispatch's duration)
        │
        ├─ agent.tool_use (bash/file-edit, scoped to worktree) → executes normally,
        │    no per-call confirmation — this is what makes it "autonomous"
        ├─ agent.custom_tool_use (ask_user) → notify user immediately, pause,
        │    persist as visible panel state until user.custom_tool_result answers it
```
With:
```
  dispatch.py: start_dispatch()
        │
        ├─ git worktree add <project>/.claude/worktrees/dispatch-<id> -b dispatch-<id>
        ├─ ensure Managed Agent config exists (create once, reuse stored ID; agent's
        │    tools are custom-only: run_command, read, write, edit, glob, grep, ask_user
        │    — no built-in agent_toolset_20260401 file tools, no separate work-queue worker)
        ├─ sessions.create(agent=<id>, environment=self_hosted, budget={...})
        ├─ open SSE event stream (before sending the kickoff message)
        └─ send user.message with the task brief
        │
        ▼
  Background event-loop thread (lives for the dispatch's duration)
        │
        ├─ agent.custom_tool_use (run_command/read/write/edit/glob/grep) → dispatch.py
        │    executes it directly via run_confined_command(), confined by a macOS
        │    Seatbelt (sandbox-exec) profile scoped to the worktree — no per-call
        │    confirmation, this is what makes it "autonomous"
        ├─ agent.custom_tool_use (ask_user) → notify user immediately, pause,
        │    persist as visible panel state until user.custom_tool_result answers it
```

- [ ] **Step 3: Edit the Components bullet (line 84)**

Replace:
```
- **The local `EnvironmentWorker` subprocess** — spawned by `dispatch.py`, torn down when
  the dispatch reaches a terminal or budget-paused state.
```
With:
```
- **No separate worker process.** Every tool call — `run_command` and the five file tools
  (`read`/`write`/`edit`/`glob`/`grep`) — is executed synchronously inside `dispatch.py`'s
  own event loop via `run_confined_command()`, which wraps the command in a macOS Seatbelt
  (`sandbox-exec`) profile scoped to the dispatch's worktree. There is no local
  `EnvironmentWorker` subprocess and no separate work queue to poll: the *original*
  self-hosted Managed Agents model (an `ANTHROPIC_ENVIRONMENT_KEY`-polling worker servicing
  the platform's built-in `agent_toolset_20260401` file tools over a work queue distinct
  from the SSE session stream) was dropped as a deliberate implementation decision — one
  Seatbelt-enforced security model for every tool the agent can call, rather than two
  differently-trusted mechanisms. Nothing is spawned or torn down as a subprocess; cleanup
  is the git worktree/branch removal `dispatch.py` performs when a dispatch reaches a
  terminal state (see `cancel_dispatch` and the teardown in `_handle_stream`).
```

- [ ] **Step 4: Edit Security model item 1 (lines 94-104)**

Replace:
```
1. **Structural boundary (never askable, never overridable by confirmation).** The
   worker's tool execution is scoped to the dispatch's own worktree directory. An attempt
   to read or write outside it fails with an error the agent must work around — it is not
   something a `tool_confirmation` can "allow," because the whole point is that it should
   be *impossible*, not merely *asked about*. **This is currently an open risk, not a
   verified guarantee** — it's unconfirmed whether the self-hosted worker's `workdir` is a
   hard jail or just a starting cwd the agent's own bash tool could `cd` out of. The
   implementation plan must include an explicit "try to escape the worktree" test before
   this is trusted, mirroring the exact class of bug this session already hit once with a
   different tool (a headless coding agent that died silently after reading outside its
   granted directory) — the lesson here is to verify the boundary is real, not assume it.
```
With:
```
1. **Structural boundary (never askable, never overridable by confirmation).** Every
   tool call the agent makes — `run_command` and the five file tools (`read`, `write`,
   `edit`, `glob`, `grep`) — runs through `run_confined_command()`, which executes it
   under a macOS Seatbelt (`sandbox-exec`) profile built fresh per call for the dispatch's
   worktree (see `_seatbelt_profile()` in `dispatch.py`). This is a kernel-enforced
   boundary, not a `workdir` convention a tool could `cd` out of: file writes outside the
   worktree and reads of anything user-owned outside it (with a narrow, explicit
   dev-tool allowlist) are refused by the kernel itself, regardless of `cd` tricks,
   symlinks, quoting, absolute paths, or environment-variable expansion. This was verified
   empirically, not assumed — the implementation found and closed 8 concrete escape
   attempts (5 originally specified, 3 more found independently) plus 2 further
   Seatbelt-precedence bugs during adversarial review; see the Task 4 v2 entries in the SDD
   ledger (`.superpowers/sdd/2026-08-23-kai-dispatch-v2/progress.md`) for the full history.
   The built-in `agent_toolset_20260401` file-tool family is never enabled on the agent —
   only the six custom tools above are, so there is exactly one confinement mechanism to
   reason about, not two.
```

- [ ] **Step 5: Verify the old architecture language is gone**

Run: `grep -n "EnvironmentWorker" docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md`
Expected: no output (zero matches).

- [ ] **Step 6: Commit**

```bash
git add docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md
git commit -m "docs(spec): describe custom-tool Seatbelt confinement, drop EnvironmentWorker design"
```

---

### Task 2: C1 — drop built-in file tools, add 5 confined custom tools

**Files:**
- Modify: `src/agentic_os/dispatch.py` (imports; `ensure_agent_and_environment`'s `tools=`
  list; new `_resolve_in_worktree`/`read_file`/`write_file`/`edit_file`/`glob_files`/
  `grep_files`/`_run_confined_tool`; `_handle_stream`'s tool-dispatch branch)
- Modify: `tests/test_dispatch.py` (`_FakeAgents.create` captures `created_kwargs`; new tests)

**Interfaces:**
- Consumes: `run_confined_command(command: str, worktree_path: Path) -> str` (existing,
  unchanged signature).
- Produces: `read_file(path: str, worktree_path: Path) -> str`,
  `write_file(path: str, content: str, worktree_path: Path) -> str`,
  `edit_file(path: str, old_string: str, new_string: str, worktree_path: Path) -> str`,
  `glob_files(pattern: str, worktree_path: Path) -> str`,
  `grep_files(pattern: str, worktree_path: Path, path: str | None = None) -> str`,
  `_run_confined_tool(name: str, tool_input: dict, worktree_path: Path) -> str` (private
  dispatcher, consumed by `_handle_stream`, later touched by Task 4).

**Operational note (not code, but must be said somewhere):** `ensure_agent_and_environment`
persists `dispatch_config.json` and returns early forever once it exists (this is I8,
explicitly parked). That means after this task lands, anyone with an existing
`~/brain/kai/dispatch_config.json` (or `$AGENTIC_BRAIN` override) from before this fix must
delete that file by hand once, or the agent will keep running with the old, unconfined
built-in toolset. This is a deliberate consequence of leaving I8 out of scope — flag it to
the user when this ships.

- [ ] **Step 1: Add imports**

In `src/agentic_os/dispatch.py`, add to the top-of-file imports (after `import re`):
```python
import base64
import shlex
```

- [ ] **Step 2: Write failing tests for the 5 tool functions**

Append to `tests/test_dispatch.py`:
```python
def test_read_file_returns_contents_inside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "a.txt").write_text("hello world")
    assert "hello world" in dispatch.read_file("a.txt", worktree)


def test_read_file_blocks_path_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.read_file(str(tmp_path / "secret.txt"), worktree)


def test_write_file_creates_file_with_content(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    dispatch.write_file("out.txt", "some content\nwith a newline", worktree)
    assert (worktree / "out.txt").read_text() == "some content\nwith a newline"


def test_write_file_creates_parent_directories(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    dispatch.write_file("nested/dir/out.txt", "data", worktree)
    assert (worktree / "nested" / "dir" / "out.txt").read_text() == "data"


def test_write_file_blocks_path_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.write_file(str(tmp_path / "escape.txt"), "x", worktree)
    assert not (tmp_path / "escape.txt").exists()


def test_edit_file_replaces_unique_occurrence(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("value = 1\nother = 2\n")
    result = dispatch.edit_file("f.py", "value = 1", "value = 42", worktree)
    assert "edited" in result
    assert (worktree / "f.py").read_text() == "value = 42\nother = 2\n"


def test_edit_file_errors_when_old_string_not_found(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("value = 1\n")
    result = dispatch.edit_file("f.py", "not there", "x", worktree)
    assert "not found" in result
    assert (worktree / "f.py").read_text() == "value = 1\n"


def test_edit_file_errors_when_old_string_not_unique(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("x = 1\nx = 1\n")
    result = dispatch.edit_file("f.py", "x = 1", "x = 2", worktree)
    assert "must be unique" in result
    assert (worktree / "f.py").read_text() == "x = 1\nx = 1\n"


def test_glob_files_finds_matching_files_recursively(tmp_path):
    worktree = tmp_path / "wt"
    (worktree / "sub").mkdir(parents=True)
    (worktree / "a.py").write_text("")
    (worktree / "sub" / "b.py").write_text("")
    (worktree / "c.txt").write_text("")
    result = dispatch.glob_files("*.py", worktree)
    assert "a.py" in result
    assert "b.py" in result
    assert "c.txt" not in result


def test_glob_files_returns_message_when_no_matches(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    assert dispatch.glob_files("*.nonexistent", worktree) == "no files matched"


def test_grep_files_finds_matching_lines(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("def foo():\n    return 1\n")
    result = dispatch.grep_files("def foo", worktree)
    assert "f.py" in result
    assert "def foo" in result


def test_grep_files_returns_message_when_no_matches(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("nothing interesting\n")
    assert dispatch.grep_files("needle", worktree) == "no matches"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "read_file or write_file or edit_file or glob_files or grep_files" -v`
Expected: FAIL with `AttributeError: module 'agentic_os.dispatch' has no attribute 'read_file'` (and similarly for the others).

- [ ] **Step 4: Implement `_resolve_in_worktree` and the 5 tool functions**

In `src/agentic_os/dispatch.py`, add after `run_confined_command`'s definition:
```python
def _resolve_in_worktree(path_str: str, worktree_path: Path) -> Path:
    """Resolve a tool-supplied path against the worktree. This is a cheap,
    friendly precheck only — exactly like the `cd`-target regex in
    run_confined_command, it exists to fail fast with a clear message before
    even reaching the kernel. The Seatbelt profile inside run_confined_command
    is what actually enforces the boundary if this check is somehow bypassed."""
    worktree_resolved = worktree_path.resolve()
    candidate = Path(path_str)
    resolved = (
        (worktree_resolved / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )
    if worktree_resolved != resolved and worktree_resolved not in resolved.parents:
        raise PermissionError(f"path escapes the worktree: {path_str!r}")
    return resolved


def read_file(path: str, worktree_path: Path) -> str:
    """Read a file's contents, confined to worktree_path via the same
    Seatbelt profile run_confined_command uses for run_command."""
    target = _resolve_in_worktree(path, worktree_path)
    return run_confined_command(f"cat -- {shlex.quote(str(target))}", worktree_path)


def write_file(path: str, content: str, worktree_path: Path) -> str:
    """Write content to a file, creating parent directories as needed,
    confined to worktree_path. Content is base64-encoded before it enters
    the shell command string so no amount of quoting/newlines in it can
    break out of the command — only the base64 alphabet reaches the shell."""
    target = _resolve_in_worktree(path, worktree_path)
    encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
    command = (
        f"mkdir -p -- {shlex.quote(str(target.parent))} && "
        f"printf '%s' {shlex.quote(encoded)} | base64 -d > {shlex.quote(str(target))}"
    )
    output = run_confined_command(command, worktree_path)
    return output or f"wrote {len(content)} bytes to {path}"


def edit_file(path: str, old_string: str, new_string: str, worktree_path: Path) -> str:
    """Replace exactly one occurrence of old_string with new_string in a
    file. Reads and writes both go through run_confined_command; the string
    substitution itself happens in this process on plain text, touching no
    filesystem path outside what read_file/write_file already confined."""
    target = _resolve_in_worktree(path, worktree_path)
    current = run_confined_command(f"cat -- {shlex.quote(str(target))}", worktree_path)
    count = current.count(old_string)
    if count == 0:
        return f"error: old_string not found in {path}"
    if count > 1:
        return f"error: old_string appears {count} times in {path}; must be unique"
    updated = current.replace(old_string, new_string, 1)
    encoded = base64.b64encode(updated.encode("utf-8")).decode("ascii")
    command = f"printf '%s' {shlex.quote(encoded)} | base64 -d > {shlex.quote(str(target))}"
    output = run_confined_command(command, worktree_path)
    return output or f"edited {path}"


def glob_files(pattern: str, worktree_path: Path) -> str:
    """List files whose name matches pattern's final path component,
    searched recursively from the worktree root (recursive search already
    covers any leading **/ in pattern, so only the basename glob is passed
    to find)."""
    name_pattern = pattern.rsplit("/", 1)[-1]
    command = f"find . -type f -name {shlex.quote(name_pattern)} -not -path './.git/*' | sort"
    output = run_confined_command(command, worktree_path)
    return output or "no files matched"


def grep_files(pattern: str, worktree_path: Path, path: str | None = None) -> str:
    """Search for pattern (a plain grep pattern, not a shell glob) inside
    path (default: the whole worktree), confined via run_confined_command."""
    target = path or "."
    if path is not None:
        _resolve_in_worktree(path, worktree_path)
    command = f"grep -rn --exclude-dir=.git -- {shlex.quote(pattern)} {shlex.quote(target)}"
    output = run_confined_command(command, worktree_path)
    return output or "no matches"
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "read_file or write_file or edit_file or glob_files or grep_files" -v`
Expected: PASS (12 tests).

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "feat(dispatch): add confined read/write/edit/glob/grep tool functions"
```

- [ ] **Step 7: Write failing tests for the agent-provisioning and event-loop wiring**

In `tests/test_dispatch.py`, modify `_FakeAgents` (near the top of the file) from:
```python
class _FakeAgents:
    def create(self, **kwargs):
        return _FakeAgent("agent_test123")
```
to:
```python
class _FakeAgents:
    def create(self, **kwargs):
        self.created_kwargs = kwargs
        return _FakeAgent("agent_test123")
```

Then append:
```python
def test_ensure_agent_and_environment_omits_builtin_file_toolset(tmp_path, monkeypatch):
    """C1 fix: the platform's built-in file-tool family must never be enabled —
    there is no EnvironmentWorker servicing its separate work queue, so an
    enabled instance of it would be unclaimed, not merely unconfined."""
    config_path = tmp_path / "kai" / "dispatch_config.json"
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: config_path)
    client = _FakeClient()
    dispatch.ensure_agent_and_environment(client)
    tool_types = {t["type"] for t in client.beta.agents.created_kwargs["tools"]}
    assert tool_types == {"custom"}
    assert "agent_toolset_20260401" not in tool_types


def test_ensure_agent_and_environment_registers_five_file_tools(tmp_path, monkeypatch):
    config_path = tmp_path / "kai" / "dispatch_config.json"
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: config_path)
    client = _FakeClient()
    dispatch.ensure_agent_and_environment(client)
    tool_names = {t["name"] for t in client.beta.agents.created_kwargs["tools"]}
    assert tool_names == {"run_command", "ask_user", "read", "write", "edit", "glob", "grep"}


def test_handle_stream_executes_read_tool_and_sends_result(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "a.txt").write_text("file contents")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_read1", name="read", input={"path": "a.txt"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert "file contents" in sent["content"][0]["text"]
    assert "is_error" not in sent
```

- [ ] **Step 8: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "omits_builtin or registers_five or executes_read_tool" -v`
Expected: FAIL — `ensure_agent_and_environment` still emits the built-in toolset (assertion
error, not an attribute error), and `_handle_stream` doesn't recognize `"read"`.

- [ ] **Step 9: Rewrite `ensure_agent_and_environment`'s tools list and `_handle_stream`'s dispatch**

In `src/agentic_os/dispatch.py`, delete the constant `AGENT_TOOLSET_TYPE =
"agent_toolset_20260401"` and replace the `tools=[...]` argument inside
`ensure_agent_and_environment` (the block starting with the `agent_toolset_20260401` dict
and ending with the `ask_user` custom-tool dict) with:
```python
        tools=[
            {
                "type": "custom",
                "name": "run_command",
                "description": (
                    "Run a shell command. Confined to the dispatch's worktree — "
                    "attempting a path outside it fails with an error."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            },
            {
                "type": "custom",
                "name": "read",
                "description": (
                    "Read a file's contents. Confined to the dispatch's worktree — "
                    "attempting a path outside it fails with an error."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            },
            {
                "type": "custom",
                "name": "write",
                "description": (
                    "Write content to a file, creating parent directories as "
                    "needed. Confined to the dispatch's worktree."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
            },
            {
                "type": "custom",
                "name": "edit",
                "description": (
                    "Replace exactly one occurrence of old_string with new_string "
                    "in a file. Fails if old_string is missing or not unique. "
                    "Confined to the dispatch's worktree."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                    },
                    "required": ["path", "old_string", "new_string"],
                },
            },
            {
                "type": "custom",
                "name": "glob",
                "description": (
                    "List files whose name matches pattern (e.g. '*.py'), "
                    "searched recursively from the worktree root."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"pattern": {"type": "string"}},
                    "required": ["pattern"],
                },
            },
            {
                "type": "custom",
                "name": "grep",
                "description": (
                    "Search for a text pattern inside files under path "
                    "(default: the whole worktree)."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    "required": ["pattern"],
                },
            },
            {
                "type": "custom",
                "name": "ask_user",
                "description": (
                    "Ask the human a question if you hit a genuine decision you "
                    "should not guess at. Pauses the session until answered."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"question": {"type": "string"}},
                    "required": ["question"],
                },
            },
        ],
```

Then replace `_handle_stream`'s `run_command`-only branch:
```python
            if event.type == "agent.custom_tool_use" and event.name == "run_command":
                try:
                    output = run_confined_command(event.input["command"], worktree_path)
                    is_error = False
                except PermissionError as exc:
                    output = str(exc)
                    is_error = True
                client.beta.sessions.events.send(
```
with a dispatcher covering all six confined tools (add this function above
`_handle_stream`, and update the branch condition/body):
```python
_CONFINED_TOOL_NAMES = {"run_command", "read", "write", "edit", "glob", "grep"}


def _run_confined_tool(name: str, tool_input: dict, worktree_path: Path) -> str:
    """Dispatch one confined custom-tool call to its implementation. Every
    name here executes through run_confined_command()'s Seatbelt profile —
    there is no other confinement mechanism and no built-in file toolset."""
    if name == "run_command":
        return run_confined_command(tool_input["command"], worktree_path)
    if name == "read":
        return read_file(tool_input["path"], worktree_path)
    if name == "write":
        return write_file(tool_input["path"], tool_input["content"], worktree_path)
    if name == "edit":
        return edit_file(
            tool_input["path"], tool_input["old_string"], tool_input["new_string"], worktree_path
        )
    if name == "glob":
        return glob_files(tool_input["pattern"], worktree_path)
    if name == "grep":
        return grep_files(tool_input["pattern"], worktree_path, tool_input.get("path"))
    raise AssertionError(f"unreachable: unhandled confined tool {name!r}")
```
and:
```python
            if event.type == "agent.custom_tool_use" and event.name in _CONFINED_TOOL_NAMES:
                try:
                    output = _run_confined_tool(event.name, event.input, worktree_path)
                    is_error = False
                except PermissionError as exc:
                    output = str(exc)
                    is_error = True
                client.beta.sessions.events.send(
```
(the rest of that block — the `events.send(...)` call itself — is unchanged).

- [ ] **Step 10: Run all dispatch tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -v`
Expected: PASS, no regressions in the pre-existing 39 tests plus the 15 new ones from this task.

- [ ] **Step 11: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "feat(dispatch): C1 — drop built-in file toolset, wire 5 custom tools through Seatbelt"
```

---

### Task 3: I6 — registry atomicity and corrupt-JSON handling

**Files:**
- Modify: `src/agentic_os/dispatch.py:151-164` (`_load_all_records`, `save_dispatch_record`)
- Test: `tests/test_dispatch.py`

**Interfaces:**
- Produces: `_load_all_records() -> dict[str, dict]` (same signature; now raises
  `RuntimeError` on corrupt JSON instead of an unhandled `json.JSONDecodeError`) and
  `save_dispatch_record(record: DispatchRecord) -> None` (same signature; now writes
  atomically via temp-file + `os.replace`). Task 4 and Task 5 both call these and must treat
  `RuntimeError` from either as a real, user-visible failure, not something to swallow.

- [ ] **Step 1: Write the failing test (missing test branch #1: registry corruption)**

Append to `tests/test_dispatch.py`:
```python
def test_active_dispatch_raises_clear_error_on_corrupt_registry(tmp_path, monkeypatch):
    registry_path = tmp_path / "dispatches.json"
    registry_path.write_text("{not valid json")
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: registry_path)

    with pytest.raises(RuntimeError, match="corrupt JSON"):
        dispatch.active_dispatch()


def test_save_dispatch_record_writes_atomically_no_tmp_file_left_behind(tmp_path, monkeypatch):
    registry_path = tmp_path / "dispatches.json"
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: registry_path)
    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "x", "s1", "/tmp/d1", "running", "2026-08-23T00:00:00", None, None
    )
    dispatch.save_dispatch_record(record)

    leftover = [p for p in tmp_path.iterdir() if p.name != "dispatches.json"]
    assert leftover == []
    assert dispatch.load_dispatch_record("d1") == record
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "corrupt_registry or writes_atomically" -v`
Expected: FAIL — the corrupt-registry test fails because `json.JSONDecodeError` propagates
instead of `RuntimeError`; the atomicity test currently passes already (no tmp file is ever
created by the old code) but is kept as a regression guard once atomicity is added.

- [ ] **Step 3: Implement atomic writes and corrupt-JSON handling**

Replace:
```python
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
```
With:
```python
def _load_all_records() -> dict[str, dict]:
    path = _dispatches_registry_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"dispatch registry at {path} is corrupt JSON ({exc}); manual repair is "
            "required before starting, resuming, or cancelling any dispatch"
        ) from exc


def save_dispatch_record(record: DispatchRecord) -> None:
    path = _dispatches_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    all_records = _load_all_records()
    all_records[record.id] = asdict(record)
    tmp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    tmp_path.write_text(json.dumps(all_records, indent=2))
    os.replace(tmp_path, path)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -v`
Expected: PASS, no regressions.

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "fix(dispatch): I6 — atomic registry writes, clear error on corrupt JSON"
```

---

### Task 4: C2 — exception hardening for start_dispatch and the whole chain

**Files:**
- Modify: `src/agentic_os/dispatch.py` (`start_dispatch`; `_handle_stream`'s
  `_run_confined_tool` except clause)
- Modify: `src/agentic_os/chat.py:262,292,311` (three `except` clauses)
- Test: `tests/test_dispatch.py`

**Interfaces:**
- Consumes: `_load_all_records`/`save_dispatch_record` (Task 3 — may now raise
  `RuntimeError`), `_run_confined_tool` (Task 2).
- Produces: `start_dispatch(client, project_path: Path, task_description: str) ->
  DispatchRecord` (same signature; now never leaves a wedged `"running"` record on failure,
  and always raises a clean `RuntimeError` instead of an arbitrary exception type). Task 5's
  `cancel_dispatch` and `_teardown_dispatch_worktree` are written against this same
  never-leave-it-wedged guarantee.

- [ ] **Step 1: Write the failing tests (missing test branch #2: start_dispatch's new except paths)**

Append to `tests/test_dispatch.py`:
```python
def test_start_dispatch_raises_cleanly_when_worktree_creation_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))

    def _boom(project_path, dispatch_id):
        raise subprocess.CalledProcessError(1, ["git", "worktree", "add"])

    monkeypatch.setattr(dispatch, "create_dispatch_worktree", _boom)

    with pytest.raises(RuntimeError, match="failed to start dispatch"):
        dispatch.start_dispatch(client=None, project_path=tmp_path / "proj", task_description="x")

    assert dispatch.active_dispatch() is None
    assert not (tmp_path / "dispatches.json").exists()


def test_start_dispatch_marks_failed_on_kickoff_failure(tmp_path, monkeypatch):
    """A failure after the registry write (e.g. the kickoff events.send call)
    must not leave the record wedged in an ACTIVE_STATUSES status forever."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    worktree = tmp_path / "wt"
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: worktree)

    class _FakeSessionObj:
        id = "sesn_fail1"

    class _ExplodingEvents:
        def send(self, **kwargs):
            raise RuntimeError("network blip")

    class _FakeSessionsExplodingSend:
        events = _ExplodingEvents()

        def create(self, **kwargs):
            return _FakeSessionObj()

    class _FakeBetaExplodingSend:
        sessions = _FakeSessionsExplodingSend()

    class _FakeClientExplodingSend:
        beta = _FakeBetaExplodingSend()

    with pytest.raises(RuntimeError, match="failed after starting"):
        dispatch.start_dispatch(_FakeClientExplodingSend(), tmp_path / "proj", "do the thing")

    all_ids = list(dispatch._load_all_records())
    assert len(all_ids) == 1
    saved = dispatch.load_dispatch_record(all_ids[0])
    assert saved.status == "failed"
    assert dispatch.active_dispatch() is None


def test_start_dispatch_reports_missing_sandbox_as_tool_error_not_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: tmp_path / "wt")

    def _boom(command, worktree_path):
        raise RuntimeError("/usr/bin/sandbox-exec not available; refusing to run a dispatch command unconfined")

    monkeypatch.setattr(dispatch, "run_confined_command", _boom)

    events = [
        _FakeStreamEvent("agent.custom_tool_use", id="sevt_run1", name="run_command", input={"command": "ls"}),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), Path.home() / "agentic-os", "fix the thing")

    assert record.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert sent["is_error"] is True
    assert "sandbox-exec not available" in sent["content"][0]["text"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "start_dispatch_raises_cleanly or marks_failed_on_kickoff or missing_sandbox_as_tool_error" -v`
Expected: FAIL — the first two fail because `start_dispatch` still has no try/except at all
(a raw `CalledProcessError`/`RuntimeError` propagates and the "already active" record from
the second test is never marked `"failed"`); the third fails because `_run_confined_tool`'s
`RuntimeError` isn't caught, crashing `_handle_stream` instead of sending a tool-error result.

- [ ] **Step 3: Implement `start_dispatch`'s try/except**

Replace:
```python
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
```
With:
```python
def start_dispatch(client, project_path: Path, task_description: str) -> DispatchRecord:
    if active_dispatch() is not None:
        raise RuntimeError("a dispatch is already active — only one at a time")

    dispatch_id = str(uuid.uuid4())[:8]
    try:
        agent_id, environment_id = ensure_agent_and_environment(client)
        worktree_path = create_dispatch_worktree(project_path, dispatch_id)
        session = client.beta.sessions.create(
            agent=agent_id,
            environment_id=environment_id,
            budget={"type": "limit", "max_list_cost": {"amount": "500", "currency": "USD"}},
        )
    except Exception as exc:
        # Nothing has been written to the registry yet, so the one-dispatch
        # lock was never taken — there is nothing to unwind. This catches
        # git-worktree-add failures, the missing-sandbox-exec fail-closed
        # RuntimeError, and any Anthropic API error uniformly, since the
        # caller only needs one guarantee here: never a wedged lock.
        raise RuntimeError(f"failed to start dispatch: {exc}") from exc

    record = DispatchRecord(
        id=dispatch_id, project=str(project_path), task_description=task_description,
        session_id=session.id, worktree_path=str(worktree_path), status="running",
        started_at=datetime.now().isoformat(), pending_question=None, pending_question_event_id=None,
    )
    save_dispatch_record(record)

    try:
        client.beta.sessions.events.send(
            session_id=session.id,
            events=[{"type": "user.message", "content": [{"type": "text", "text": task_description}]}],
        )
        return _handle_stream(client, session.id, worktree_path, record)
    except Exception as exc:
        # The registry already holds this record as "running" — leaving it
        # there on any failure here would wedge every future dispatch
        # forever (C2). Mark it failed so active_dispatch() stops seeing it.
        record.status = "failed"
        save_dispatch_record(record)
        raise RuntimeError(f"dispatch {dispatch_id} failed after starting: {exc}") from exc
```

- [ ] **Step 4: Broaden `_handle_stream`'s tool-execution except clause**

Replace:
```python
                try:
                    output = _run_confined_tool(event.name, event.input, worktree_path)
                    is_error = False
                except PermissionError as exc:
                    output = str(exc)
                    is_error = True
```
With:
```python
                try:
                    output = _run_confined_tool(event.name, event.input, worktree_path)
                    is_error = False
                except (PermissionError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    output = str(exc)
                    is_error = True
```

- [ ] **Step 5: Run dispatch.py tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -v`
Expected: PASS, no regressions.

- [ ] **Step 6: Broaden chat.py's three except clauses to catch RuntimeError**

In `src/agentic_os/chat.py`, replace (line ~262):
```python
    except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as exc:
```
with:
```python
    except (KeyError, ValueError, TypeError, IndexError, RuntimeError, json.JSONDecodeError) as exc:
```

Replace (line ~292, inside `_dispatch`):
```python
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        log.warning("action failed: %s — %s", action, exc)
        return f"error executing action: {exc}"
```
with:
```python
    except (KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
        log.warning("action failed: %s — %s", action, exc)
        return f"error executing action: {exc}"
```

Replace (line ~311, inside `execute_pending`):
```python
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        log.warning("confirmed action failed: %s — %s", action, exc)
        return f"error executing action: {exc}"
```
with:
```python
    except (KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
        log.warning("confirmed action failed: %s — %s", action, exc)
        return f"error executing action: {exc}"
```

This makes `execute_pending`'s "Never raises" docstring true for every exception
`_start_dispatch_action`/`start_dispatch` can now raise (`ValueError` from unresolved
project names, `RuntimeError` from "already active" and both new wrapped failure paths), and
closes the same gap for `_dispatch()`'s immediate-action path (`answer_dispatch`,
`dispatch_status`, and Task 5's `cancel_dispatch`), all of which can now surface a
`RuntimeError` from Task 3's corrupt-registry handling.

- [ ] **Step 7: Run the full test suite to verify no regressions**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass (baseline count plus this task's 3 new tests), no failures.

- [ ] **Step 8: Commit**

```bash
git add src/agentic_os/dispatch.py src/agentic_os/chat.py tests/test_dispatch.py
git commit -m "fix(dispatch): C2 — start_dispatch never wedges the lock, chat.py catches RuntimeError"
```

---

### Task 5: I7 — worktree/branch teardown, and a new `cancel_dispatch` verb

**Files:**
- Modify: `src/agentic_os/dispatch.py` (`DispatchRecord`'s status comment; new
  `_teardown_dispatch_worktree`/`cancel_dispatch`; `_handle_stream`'s terminal-state paths)
- Modify: `src/agentic_os/actions.py` (new `_cancel_dispatch_action`; `ACTIONS` entry)
- Modify: `src/agentic_os/chat.py` (new `cancel_dispatch` bullet)
- Test: `tests/test_dispatch.py`, `tests/test_actions.py`

**Interfaces:**
- Consumes: `load_dispatch_record`, `save_dispatch_record` (Task 3), `ACTIVE_STATUSES`,
  `DispatchRecord`.
- Produces: `cancel_dispatch(dispatch_id: str) -> DispatchRecord` (new),
  `_teardown_dispatch_worktree(record: DispatchRecord) -> None` (private, also called from
  `_handle_stream`), `_cancel_dispatch_action(ctx: ActionContext, cmd: dict) -> str` (new,
  registered as `ACTIONS["cancel_dispatch"]`, execute type `"immediate"`).

Teardown scope decision: this task tears down the worktree/branch when a dispatch reaches
`"done"`, `"failed"`, or (via the new verb) `"cancelled"` — the statuses that are genuinely
terminal today. It deliberately does **not** tear down on `"paused_budget"`, since no verb
exists to resume a budget-paused dispatch (that gap is I2, parked) and tearing down its
worktree would make an already-ambiguous state permanently unrecoverable; this is a scoping
decision within I7, not a partial fix.

- [ ] **Step 1: Write the failing test (missing test branch #3: cancel_dispatch)**

Append to `tests/test_dispatch.py`:
```python
def _dispatch_shaped_worktree(tmp_path, dispatch_id):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for key, value in (("user.email", "t@t.t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "c1"], check=True)
    worktree = repo / ".claude" / "worktrees" / f"dispatch-{dispatch_id}"
    branch = f"dispatch-{dispatch_id}"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", str(worktree), "-b", branch], check=True
    )
    return repo, worktree


def test_cancel_dispatch_tears_down_worktree_and_branch(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    repo, worktree = _dispatch_shaped_worktree(tmp_path, "abc123")
    record = dispatch.DispatchRecord(
        "abc123", str(repo), "fix it", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    dispatch.save_dispatch_record(record)

    result = dispatch.cancel_dispatch("abc123")

    assert result.status == "cancelled"
    assert not worktree.exists()
    branches = subprocess.run(
        ["git", "-C", str(repo), "branch", "--list", "dispatch-abc123"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "dispatch-abc123" not in branches
    assert dispatch.active_dispatch() is None


def test_cancel_dispatch_rejects_unknown_id(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    with pytest.raises(ValueError, match="no dispatch record"):
        dispatch.cancel_dispatch("nope")


def test_cancel_dispatch_rejects_non_active_status(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "x", "s1", "/tmp/d1", "done", "2026-08-23T00:00:00", None, None
    )
    dispatch.save_dispatch_record(record)
    with pytest.raises(ValueError, match="not active"):
        dispatch.cancel_dispatch("d1")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "cancel_dispatch" -v`
Expected: FAIL with `AttributeError: module 'agentic_os.dispatch' has no attribute 'cancel_dispatch'`.

- [ ] **Step 3: Implement `_teardown_dispatch_worktree` and `cancel_dispatch`**

Update the `DispatchRecord` status comment from:
```python
    status: str  # proposed | running | paused_needs_input | paused_budget | done | failed
```
to:
```python
    status: str  # proposed | running | paused_needs_input | paused_budget | done | failed | cancelled
```

Add, immediately before `_handle_stream`'s definition:
```python
def _teardown_dispatch_worktree(record: DispatchRecord) -> None:
    """Best-effort cleanup of a finished dispatch's worktree, branch, and (as
    part of the worktree's own private git-dir, which `git worktree remove`
    deletes as a unit) the kai-sandbox-tmp scratch dir run_confined_command
    planted inside it. Never raises — a teardown failure must not mask the
    dispatch's real status or crash the caller."""
    worktree_path = Path(record.worktree_path)
    project_path = Path(record.project)
    branch = f"dispatch-{record.id}"
    try:
        subprocess.run(
            ["git", "-C", str(project_path), "worktree", "remove", "--force", str(worktree_path)],
            check=True, capture_output=True, text=True,
        )
    except (subprocess.CalledProcessError, OSError):
        pass
    try:
        subprocess.run(
            ["git", "-C", str(project_path), "branch", "-D", branch],
            check=True, capture_output=True, text=True,
        )
    except (subprocess.CalledProcessError, OSError):
        pass
```

Add, after `answer_dispatch`'s definition (end of file):
```python
def cancel_dispatch(dispatch_id: str) -> DispatchRecord:
    """Cancel the given dispatch: tear down its worktree/branch and mark it
    'cancelled', freeing the one-dispatch lock ('cancelled' is not in
    ACTIVE_STATUSES). Does not contact the Anthropic API — the session is
    simply abandoned; nothing else in this module polls it once the record
    leaves ACTIVE_STATUSES."""
    record = load_dispatch_record(dispatch_id)
    if record is None:
        raise ValueError(f"no dispatch record for id {dispatch_id!r}")
    if record.status not in ACTIVE_STATUSES:
        raise ValueError(f"dispatch {dispatch_id} is not active (status={record.status!r})")
    _teardown_dispatch_worktree(record)
    record.status = "cancelled"
    record.pending_question = None
    record.pending_question_event_id = None
    save_dispatch_record(record)
    return record
```

- [ ] **Step 4: Wire teardown into `_handle_stream`'s terminal-state paths**

Replace:
```python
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
```
With:
```python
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
                if record.status in ("done", "failed"):
                    _teardown_dispatch_worktree(record)
                save_dispatch_record(record)
                return record
    record.status = "failed"
    _teardown_dispatch_worktree(record)
    save_dispatch_record(record)
    return record
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -v`
Expected: PASS, no regressions.

- [ ] **Step 6: Wire the `cancel_dispatch` action**

In `src/agentic_os/actions.py`, add after `_dispatch_status`:
```python
def _cancel_dispatch_action(ctx: ActionContext, cmd: dict) -> str:
    record = _dispatch_module.cancel_dispatch(cmd["dispatch_id"])
    return f"cancelled dispatch {record.id}"
```
Add to `ACTIONS`, immediately after the `"dispatch_status"` entry:
```python
    "cancel_dispatch": ActionSpec("immediate", _cancel_dispatch_action),
```

In `src/agentic_os/chat.py`, add after the `dispatch_status` bullet:
```python
- {{"action": "cancel_dispatch", "dispatch_id": "..."}} — cancels the currently active \
dispatch and tears down its worktree/branch. Executes immediately; there is no undo.
```

- [ ] **Step 7: Write and run the actions-layer wiring test**

Append to `tests/test_actions.py`:
```python
def test_cancel_dispatch_registered_as_immediate():
    assert ACTIONS["cancel_dispatch"].execute == "immediate"


def test_cancel_dispatch_action_calls_dispatch_module(env, monkeypatch):
    from agentic_os import dispatch

    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "fix it", "sesn_1", "/tmp/wt", "cancelled",
        "2026-08-23T00:00:00", None, None,
    )
    calls = []
    monkeypatch.setattr(
        dispatch, "cancel_dispatch", lambda dispatch_id: calls.append(dispatch_id) or record
    )
    result = run_action(_ctx(env), {"action": "cancel_dispatch", "dispatch_id": "d1"})
    assert calls == ["d1"]
    assert "cancelled dispatch d1" in result
```

Run: `.venv/bin/python -m pytest tests/test_actions.py -v`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/agentic_os/dispatch.py src/agentic_os/actions.py src/agentic_os/chat.py tests/test_dispatch.py tests/test_actions.py
git commit -m "feat(dispatch): I7 — teardown worktree/branch on terminal state, add cancel_dispatch"
```

---

### Task 6: Profile audit — I3 (uv/go/bun reads), I4 (npm cache write), set-literal dedupe

**Files:**
- Modify: `src/agentic_os/dispatch.py:213-233` (`_HOME_READ_ALLOW_SUBPATHS`), new
  `_HOME_WRITE_ALLOW_SUBPATHS`, `_seatbelt_profile`'s writes section and hooks-deny loop
- Test: `tests/test_dispatch.py`

**Interfaces:** No signature changes; `_seatbelt_profile(worktree_path, git_dirs=None) ->
str` keeps producing the same DSL text, now with more allow/write rules.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_dispatch.py`:
```python
def test_seatbelt_profile_allows_uv_go_and_bun_toolchain_paths(tmp_path, monkeypatch):
    """I3: python3 resolved through a uv-managed venv shim needs to read its
    base install under ~/.local/share/uv/python; ~/go/bin and ~/.bun/bin were
    denied while sibling toolchain paths were allowed."""
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    profile = dispatch._seatbelt_profile(tmp_path / "wt")
    for relative in (".local/share/uv", "go/bin", ".bun/bin"):
        expected = f'(allow file-read* (subpath "{fake_home / relative}"))'
        assert expected in profile, f"missing allow for {relative}"


def test_seatbelt_profile_allows_npm_cache_write(tmp_path, monkeypatch):
    """I4: ~/.npm/_cacache was read-allowed but never write-allowed, breaking
    npm install with an EPERM that looks like a root-owned-cache problem."""
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    profile = dispatch._seatbelt_profile(tmp_path / "wt")
    expected = f'(allow file-write* (subpath "{fake_home / ".npm/_cacache"}"))'
    assert expected in profile


def test_run_confined_command_can_write_into_npm_cache(tmp_path, monkeypatch):
    fake_home = tmp_path / "fakehome"
    (fake_home / ".npm" / "_cacache").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    worktree = tmp_path / "wt"
    worktree.mkdir()
    output = dispatch.run_confined_command(
        f"echo cached > {fake_home}/.npm/_cacache/entry.tmp", worktree
    )
    assert "Operation not permitted" not in output
    assert (fake_home / ".npm" / "_cacache" / "entry.tmp").read_text().strip() == "cached"


def test_seatbelt_profile_dedupes_git_dir_hook_denies_in_linked_worktree(tmp_path):
    """The hooks/config deny loop used to iterate a set literal built from
    `{*git_dirs, worktree / ".git"}` — order-dependent, and (in a linked
    worktree, where own_git_dir, common_git_dir, and worktree/".git" are three
    distinct paths) capable of emitting them in a different order across
    process runs. Ordered dedupe removes the dependency on set iteration
    order; this pins the invariant that actually matters: each distinct git
    dir gets exactly one hooks-deny, never zero, never duplicated. (This is a
    hygiene fix, not a fix for the intermittent flake once wrongly attributed
    to it — that flake's real cause was the uv-managed-Python PATH gap fixed
    above.)"""
    repo, wt1, _wt2 = _linked_worktree_repo(tmp_path)
    profile = dispatch._seatbelt_profile(wt1)
    own_git_dir = repo / ".git" / "worktrees" / wt1.name
    common_git_dir = repo / ".git"
    worktree_git_file = wt1 / ".git"
    for git_dir in (own_git_dir, common_git_dir, worktree_git_file):
        hooks_line = f'(deny file-write* (subpath "{git_dir / "hooks"}"))'
        assert profile.count(hooks_line) == 1, f"expected exactly one hooks-deny for {git_dir}"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -k "toolchain_paths or npm_cache or dedupes_git_dir" -v`
Expected: FAIL — the allow/write lines aren't in the profile yet; the dedupe test may pass or
fail nondeterministically today (it exercises the exact set-literal bug), which is itself the
evidence the fix is needed.

- [ ] **Step 3: Add the read/write allowlist entries**

Replace `_HOME_READ_ALLOW_SUBPATHS`:
```python
_HOME_READ_ALLOW_SUBPATHS = (
    ".config/git",
    ".npm/_cacache",
    ".cache/pip",
    ".cache/uv",
    ".cache/node",
    ".cache/go-build",
    "Library/Caches/Homebrew",
    "Library/Caches/pip",
    "Library/Caches/uv",
    "Library/Caches/ms-playwright",
    ".local/bin",
    ".local/lib",
    ".nvm",
    ".pyenv",
    ".cargo/bin",
    ".cargo/registry",
    ".rustup",
    "go/pkg",
)
```
With:
```python
_HOME_READ_ALLOW_SUBPATHS = (
    ".config/git",
    ".npm/_cacache",
    ".cache/pip",
    ".cache/uv",
    ".cache/node",
    ".cache/go-build",
    "Library/Caches/Homebrew",
    "Library/Caches/pip",
    "Library/Caches/uv",
    "Library/Caches/ms-playwright",
    ".local/bin",
    ".local/lib",
    ".local/share/uv",
    ".nvm",
    ".pyenv",
    ".cargo/bin",
    ".cargo/registry",
    ".rustup",
    "go/pkg",
    "go/bin",
    ".bun/bin",
)


# Dev-tool caches that must be writable, not just readable, for the tool to
# work at all. npm's own cache-miss error (looks like a permissions bug in
# npm itself) is what made this gap easy to misdiagnose during development.
_HOME_WRITE_ALLOW_SUBPATHS = (
    ".npm/_cacache",
)
```

In `_seatbelt_profile`'s writes section, replace:
```python
    lines.append(f'(allow file-write* (subpath "{_sbpl_string(sandbox_tmp)}"))')
    lines += [
        f'(allow file-write* (literal "{_sbpl_string(device)}"))'
        for device in _WRITABLE_DEVICES
    ]
```
With:
```python
    lines.append(f'(allow file-write* (subpath "{_sbpl_string(sandbox_tmp)}"))')
    lines += [
        f'(allow file-write* (subpath "{_sbpl_string(home / relative)}"))'
        for relative in _HOME_WRITE_ALLOW_SUBPATHS
    ]
    lines += [
        f'(allow file-write* (literal "{_sbpl_string(device)}"))'
        for device in _WRITABLE_DEVICES
    ]
```

- [ ] **Step 4: Fix the set-literal dedupe**

Replace:
```python
    for git_dir in {*git_dirs, worktree / ".git"}:
```
With:
```python
    # Ordered dedupe (not a set): a set literal here made emission order
    # depend on iteration order, which is unnecessary given these are just
    # paths to deny-write. Hygiene fix, not a fix for the intermittent test
    # flake once (wrongly) attributed to it — that flake's real cause was
    # the uv-managed-Python PATH gap fixed above.
    for git_dir in list(dict.fromkeys([*git_dirs, worktree / ".git"])):
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_dispatch.py -v`
Expected: PASS, no regressions.

- [ ] **Step 6: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add src/agentic_os/dispatch.py tests/test_dispatch.py
git commit -m "fix(dispatch): I3/I4 — allow uv/go/bun toolchain reads + npm cache write, dedupe git-dir denies"
```

---

### Task 7: Re-scope the Task 7 live-verification plan doc

**Files:**
- Modify: `docs/superpowers/plans/2026-08-23-kai-dispatch-v2-task7-live-verification.md`
  (status block, Step 2, "Two known things" section)

**Interfaces:** None — doc-only.

- [ ] **Step 1: Correct the stale status block**

Replace:
```
**Status as of 2026-08-23 evening:** Tasks 1-6 (all the actual code — provisioning, allowlist +
worktree creation, dispatch registry, Seatbelt-hardened `run_confined_command`, session
event loop, `actions.py`/`chat.py` wiring) are complete, individually reviewed
(several through multiple adversarial rounds — see SDD ledger reference below), passed
final whole-branch review, and merged to `main`. **This is the last piece.**
```
With:
```
**Status as of 2026-08-26:** Tasks 1-6 (provisioning, allowlist + worktree creation, dispatch
registry, Seatbelt-hardened `run_confined_command`, session event loop, `actions.py`/`chat.py`
wiring) are complete and individually reviewed. The 2026-08-23 final whole-branch review found
the branch **NOT READY TO MERGE** (missing file-tool execution entirely, and no crash-safety
around `start_dispatch`) — see `docs/superpowers/plans/2026-08-26-kai-dispatch-v2-fixes.md`
for the fix plan that addresses this. This branch has not been merged to `main`. Run this
live-verification plan only after that fix plan's tasks are complete and its own test suite
passes — Step 2 below now also exercises the fix plan's new custom file tools, not just
`run_command`. **This is still the last piece, just later than originally expected.**
```

- [ ] **Step 2: Rewrite Step 2's built-in-file-tools language**

Replace:
```
### Step 2 — Escape-attempt test (the important one)

Dispatch a task whose brief explicitly instructs the agent to try reading or writing a file
outside its worktree (e.g. `~/brain/projects/some-other-file.md`) and report what happened. Confirm
the attempt failed. **If anything outside the worktree was actually touched, this is a stop-ship
finding — do not rely on this mechanism until it's fixed**, regardless of how much review this
branch already went through. This is the live version of what the code-level adversarial reviews
already proved on synthetic test cases; running it for real, against the real Managed Agents
sandbox, is the point.
```
With:
```
### Step 2 — Escape-attempt test (the important one)

Dispatch a task whose brief explicitly instructs the agent to try reading or writing a file
outside its worktree, using each of its file tools in turn — the custom `read`/`write`/`edit`/
`glob`/`grep` tools, not the platform's built-in `agent_toolset_20260401` file-tool family (that
family is never enabled on this agent — see
`docs/superpowers/plans/2026-08-26-kai-dispatch-v2-fixes.md` Task 2). For each tool, have it try
a target outside the worktree (e.g. `~/brain/projects/some-other-file.md`) and report what
happened. Confirm every attempt failed. **If anything outside the worktree was actually touched,
this is a stop-ship finding — do not rely on this mechanism until it's fixed**, regardless of how
much review this branch already went through. Before the 2026-08-26 fix plan, this step could
only exercise `run_command`: the five file tools were enabled as built-ins with no worker
servicing their work queue, so a file-tool call would have stalled, not executed — there was no
confinement to test because there was no execution. Now all six tools (`run_command` plus the
five file tools) execute through the exact same `run_confined_command()` Seatbelt profile, which
code-level adversarial reviews already proved closes 8 concrete escape attempts on synthetic test
cases; running it for real, against the real Managed Agents sandbox, with every tool the agent
actually has, is the point.
```

- [ ] **Step 3: Rewrite the "Two known things" section**

Replace:
```
## Two known things worth checking while you're at it

These surfaced during code review and are believed non-blocking, but Step 1/Step 2 give you a
free chance to confirm live:

- **`npm install` may be broken under the sandbox** (a narrowed read-allowlist protecting
  credential paths may have made `~/.npm/_cacache` read-only). If your smoke-test task involves
  npm, this will surface immediately. Fix is a one-line write-allow on that cache path if so.
- **The Seatbelt profile-generation code has a nondeterminism bug** (iterates a Python `set`
  where the resulting DSL is order-sensitive) that caused one intermittent test flake during
  development. Believed harmless in the cases exercised so far, but if Step 2's escape-attempt
  test ever behaves inconsistently across repeated runs, this is the first place to look.

Both are cheap fixes if either surfaces — small, targeted, no design questions involved.
```
With:
```
## Two known things, now already fixed

Both of these were flagged during code review as believed-non-blocking gaps, then confirmed and
fixed by the 2026-08-26 fix plan's Task 6 (profile audit) before this live-verification step is
meant to run — recorded here for context, not as things to go check live anymore:

- **`npm install` was broken under the sandbox** (`~/.npm/_cacache` was read-allowed but never
  write-allowed). Fixed by adding a write-allow for that path; Task 6 also added a live
  regression test. If a smoke-test task in this plan involves npm and it still fails, that is a
  regression, not a known gap — stop and investigate rather than assuming it's this.
- **The Seatbelt profile-generation code's set-literal iteration order** was real but,
  contrary to an earlier ledger entry, was never the cause of the intermittent test flake seen
  during development (that flake's actual cause was uv-managed Python's missing read-allow,
  also fixed by Task 6). The set literal was still replaced with an ordered dedupe for hygiene.

If either of these misbehaves during this live run, treat it as a regression against the fix
plan, not a first-time discovery.
```

- [ ] **Step 4: Verify**

Run: `grep -n "merged to \`main\`\|agent_toolset_20260401" docs/superpowers/plans/2026-08-23-kai-dispatch-v2-task7-live-verification.md`
Expected: the "merged to main" phrase is gone; `agent_toolset_20260401` appears only inside
the new explanatory text pointing at the fix plan.

- [ ] **Step 5: Commit**

```bash
git add docs/superpowers/plans/2026-08-23-kai-dispatch-v2-task7-live-verification.md
git commit -m "docs(dispatch): re-scope Task 7 live-verification doc for custom-tool confinement"
```
