# Banner Click, Manager Chat, Build Jobs: Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** A banner click opens the room on that manager. A build request starts a headless Claude session. "Done" stays blocked until you say "ready".

**Architecture:** New `builds.py` keeps job files in `~/brain/kai/builds/`. `meeting.say` and `managers.reply` call it. `digest.send_notification` posts click-able banners. The Swift app handles `kairoom://` links.

**Tech:** Python (`uv run pytest -q`), Swift 6 (`swift test` in `meeting-room/`), `terminal-notifier`, `claude -p`.

**Spec:** `docs/superpowers/specs/2026-11-09-banner-chat-build-design.md`

## Global constraints

- Branch `kai-banner-chat`. The repo has unrelated dirty files: `git add` named files only.
- Personal projects only: `dispatch.is_allowed_project_path` true and `managers.is_een` false.
- Max 2 running jobs, 1 open job per project.
- No `--dangerously-skip-permissions`, no `main`, no push.
- Run `df -h ~` before each worktree. Stop under 20 GB free.
- Caps: Sonnet $5, Opus $10. Gemini only if Suprasidh asks.

## Review focus

| Condition | Expected |
|-----------|----------|
| Corrupt job file | Counts as open, no crash (Task 1) |
| Runner died, status `running` | Becomes `failed` (Task 1) |
| `claude` missing | Job `failed`, banner posts (Task 2) |
| Second build on one project | Refused (Task 2) |
| Odd characters in project name | URL percent-encoded, no shell (Task 4) |

## Task 1: Job store and gate

**Files:** create `src/agentic_os/builds.py`, `tests/test_builds.py`.

**Produces:**
```python
@dataclass
class Job: id; project; request; status; model; cap_usd; branch; worktree; pid; started; summary
OPEN_STATUSES = ("running", "finished", "failed")
def builds_dir(brain_root: Path) -> Path
def save_job(brain_root: Path, job: Job) -> None
def list_jobs(brain_root: Path, project: str | None = None) -> list[Job]
def open_jobs(brain_root: Path, project: str) -> list[Job]
def parse_build(reply: str) -> tuple[str, str] | None
```

- [ ] Failing tests: `parse_build("BUILD: add dark mode") == ("sonnet", "add dark mode")`; `parse_build("BUILD opus: redo auth") == ("opus", "redo auth")`; plain text gives `None`; `open_jobs` skips `ready` and `stopped`; a corrupt file counts as open; a `running` job with a dead pid returns `failed`.
- [ ] Run `uv run pytest tests/test_builds.py -q`: FAIL. Implement (files use `key: value` lines like `managers.render`). Run: PASS. Commit.

## Task 2: Start, run, stop, ready

**Files:** modify `builds.py`, `dispatch.py:191` (add `branch: str | None = None`); tests in `tests/test_builds.py`.

**Produces:**
```python
CAPS = {"sonnet": 5, "opus": 10}
def build_command(job: Job, brief: str) -> list[str]
def start_job(brain_root, project, request, model, now, spawn=subprocess.Popen) -> Job
def run_job(brain_root, project, job_id, notify) -> int  # python -m agentic_os.builds run <project> <id>
def stop_job(brain_root, project) -> str
def mark_ready(brain_root, project) -> str
```

- [ ] Failing tests: `build_command` holds `-p`, `--model`, `--max-budget-usd` `"5"`, `--permission-mode` `acceptEdits`, `--allowedTools`; never the skip flag. `start_job` raises `PermissionError` for EEN or non-allowlisted paths, `RuntimeError` for a 3rd job or a 2nd on one project; a good call saves a `running` job, branch `kai/<slug>-<id>`, and calls `spawn` once with `start_new_session=True`. `run_job` with no `claude` sets `failed` and calls `notify("Kai: <project>", ...)`. `mark_ready` moves `finished` to `ready` and refuses `running`. `stop_job` kills the pid, sets `stopped`.
- [ ] Run: FAIL. Implement. The brief is the request plus: work only on the branch, run project tests, commit, never push, end with a 3-line summary. Run: PASS. Commit.

## Task 3: Wire chat, gate, CLI

**Files:** modify `meeting.py` (`say`, `_CHAT_SYSTEM`), `managers.py:751` (`reply`), `cli.py` (`_MEETING_VERBS`, `_meeting_verb`); tests in `tests/test_meeting.py`, `tests/test_managers.py`.

- [ ] Failing tests: `reply` with "done" or "closed" raises `ValueError` ("build job") while `open_jobs` is non-empty, band unchanged. `say(..., "done", ...)` applies `reply` with no model call; "ready" calls `mark_ready`. A fake chain returning `BUILD: add dark mode` calls `start_job` once, and the text names model and cap. A `start_job` refusal returns as text. CLI `list` and `say` JSON gain `"build": {"id","status","request"} | null`. Verbs `ready` and `stopbuild` work.
- [ ] Run: FAIL. Implement. Add to `_CHAT_SYSTEM`: for a build, fix or change request, reply only `BUILD: <brief>`, or `BUILD opus: <brief>` for a redesign, many files or multi-day work. Run `uv run pytest -q`: PASS. Commit.

## Task 4: Click-able banners

**Files:** modify `digest.py:56`; test `tests/test_digest.py`.

**Produces:** `notification_command(title: str, body: str) -> list[str] | None`.

- [ ] Failing tests: `"Kai: boardom"` gives argv with `"-open", "kairoom://boardom"`; `"Kai"` gives `kairoom://room`; a space is percent-encoded; without `terminal-notifier`, `send_notification` falls back to `osascript` and logs one warning.
- [ ] Run: FAIL. Implement with an argv list, no shell. Callers keep `send_notification(title, body)`.
- [ ] `brew install terminal-notifier`. Run: PASS. Commit.

## Task 5: App opens on the link

**Files:** create `Sources/MeetingRoom/RoomLink.swift`; modify `RoomViewModel.swift`, `InputBar.swift`, `Sources/App/main.swift`, `build-app.sh` (`CFBundleURLTypes`, scheme `kairoom`); test `ViewModelTests.swift`.

**Produces:**
```swift
public enum RoomLink: Equatable { case project(String), room
    public static func parse(_ s: String) -> RoomLink? }
@Published public var focusTick = 0
public func open(_ link: RoomLink) async
```

- [ ] Failing tests: `parse("kairoom://boardom") == .project("boardom")`; `kairoom://room` gives `.room`; `http://x` gives `nil`; `open(.project("boardom"))` sets `mode == .oneOnOne`, `oneOnOneProject == "boardom"`, acks once, adds 1 to `focusTick`.
- [ ] `swift test`: FAIL. Implement. `main.swift` handles `kAEGetURL` in `applicationWillFinishLaunching`; `InputBar` focuses on `focusTick`. `swift test`: PASS. Run `build-app.sh` then `open kairoom://boardom`. Commit.

## Task 6: Job strip and Stop

**Files:** modify `Models.swift` (`Manager.build: BuildInfo?`), `Engine.swift` (`stopBuild(_ project: String) async throws`), `RoomView.swift`; test `EngineTests.swift`.

- [ ] Failing tests: `stopBuildArgs("boardom") == ["managers","stopbuild","--","boardom"]`; list JSON with and without `build` decodes.
- [ ] `swift test`: FAIL. Implement a 1-on-1 strip: "Build: <request>, <status>" and a Stop button while `running`. PASS. Commit.

## Task 7: Live proof (controller)

- [ ] `df -h ~`. Post a `boardom` banner, click it, screenshot the room.
- [ ] Type the `boardom` naming fix. Show the job reach `finished` and the branch diff.
- [ ] "done" is refused; "ready" then "done" works. An EEN build request is refused.
- [ ] Update `CLAUDE.md` (Kai managers, under 150 words) and `~/brain/projects/kai.md`.
