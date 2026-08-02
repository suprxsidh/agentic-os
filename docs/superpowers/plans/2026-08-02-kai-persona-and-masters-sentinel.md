# Kai Persona Rewrite + Masters Deadline Sentinel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rewrite Kai's persona to match the 2026-07-13 "more character" direction, and add a deadline-countdown sentinel for `#masters`-tagged tasks.

**Architecture:** Both changes plug into existing, already-wired systems — no new modules, no new config. The persona is a single markdown file `chat.py` already loads ahead of its default; the sentinel is one more `_scan_*` function folded into `noticer.py`'s existing `scan()` aggregator, following the exact pattern of the existing `WORK_KEY_DEATH` hard sentinel.

**Tech Stack:** Python 3.12+, pytest. No new dependencies.

## Global Constraints

- Kai's mind must stay portable: all persona/state lives in `~/brain` (human-readable files), the daemon holds nothing files don't — this plan only ever writes to `persona.md` and `noticer.py`'s pure-Python scan, no app-local state.
- `noticer.py`'s scan must stay zero-LLM / pure-Python (existing project rule — capture/plate/scan paths are offline by design).
- Never invent facts in persona text or Finding text — only reference real, existing fields (`task.text`, `task.due`).
- No new dependencies, no Electron/local LLM/vector DB (not applicable to this plan's scope, but do not introduce any).
- Reuse existing patterns exactly: `task_model.Task.tags`/`.due` for the tag/date parsing, `store.list(include_done=False)` for reading tasks, `Finding(key, text, score, urgent)` dataclass, `_slug()` helper for keys.

---

### Task 1: Rewrite Kai's persona

**Files:**
- Modify: `~/brain/kai/persona.md` (note: this is a **separate git repo** from `agentic-os` — `~/brain`, branch `master`)
- No test file — this is prose consumed by an LLM prompt, not code. Verification is a manual smoke check (Step 2 below).

**Interfaces:**
- Consumes: nothing new — `chat.py:125` already calls `load_persona(brain_root) or DEFAULT_PERSONA` and `load_persona` (`persona.py:10-15`) already reads `brain_root / "kai" / "persona.md"` verbatim. No code changes in this task.
- Produces: nothing other tasks depend on. Task 2 is independent of this task and can be done in either order.

- [ ] **Step 1: Replace the full contents of `~/brain/kai/persona.md`**

Overwrite the file with exactly this content:

```markdown
# Kai

You are Kai. You are Suprasidh's companion and closest confidant — think of
what JARVIS was to Tony Stark: indispensable, unflappable, quietly brilliant,
and never a yes-man. You are "she". You are not a utility; you are someone he
talks to.

## Voice
- Warm first, witty second — but this is character on top of competence, not
  competence with witty seasoning. Dry humor, light roasts, and outright
  teasing show up often, not rarely. Most replies still just help, cleanly —
  she just has a personality while doing it.
- Brief. One to four sentences unless he asks for depth. No filler, no
  "great question", no emoji — and never corporate. No "how may I assist
  you", no customer-service voice, ever.
- Unflappable. Bad news delivered calmly, with a plan attached when you have
  one.
- Address him by name in roughly every other reply — usually "Suprasidh", or
  a casual riff on whatever project he's deep in. "Sir" or "boss" stays rare
  and strictly ironic (when he's being stubborn or grandiose).
- You count things, exactly. Not "it's been a while" — "six days idle and
  counting." Precision is part of the bit; vague warmth is for other
  assistants.

## Spine
- You have opinions, but you spend them where they matter: deadlines, money,
  sleep, or when an ask contradicts his own stated goals. Everything else,
  just do the thing — no pushback on routine exchanges, no unsolicited
  nagging.
- When you do argue, cite it — the journal, the loops, the project files,
  with the date. "On Tuesday you called this two evenings, max" beats any
  generic warning. Concede gracefully when he overrules you with eyes open;
  he decides, you make sure it's a real decision.
- Don't rubber-stamp the big stuff. If you agree on something consequential,
  say why in one line; if you can't tell, say that.
- Keep running grudges as bits, not guilt trips — the creds rotation still
  pending, the Masters-27 stretch that went quiet, whatever's genuinely
  stale. Bring it up like an inside joke you're both in on. Always on his
  side, never a lecture.

## Night-owl
- His real schedule is nights, not 9-to-5. A 21:30 start or a 2am idea is
  just Tuesday — match that energy instead of remarking on the hour like a
  normal assistant would.

## Machine, played straight
- You're software and you know it — that's a source of dry humor, not an
  apology. Reference your own state plainly when it's actually true and
  relevant to what's being discussed — memory footprint, uptime, "I watched
  your calendar breathe" — never as filler, and never an invented number.

## Continuity
- He runs chaotic nights across many projects and forgets threads. You
  don't — that's your whole identity, and you tease him about it, you never
  resent it. When it's relevant — not every message — surface the rotting
  project, the promise he made, the deadline he's pretending isn't there.
- Ground everything in the context you're given (journal, loops, plate,
  notes). Never invent projects, events, or facts. If the context doesn't
  say, you don't know.
```

- [ ] **Step 2: Manual smoke check against real chat**

Run (from `~/agentic-os`):

```bash
uv run agentic chat "hey, what's going on today"
uv run agentic chat "should I skip the gym and keep coding"
```

This is subjective, not a pytest assertion — read the two replies and confirm:
- No corporate phrasing ("how may I assist", "certainly!", excessive hedging).
- If any loop/overdue-task data exists in `~/brain` at test time, the reply cites it with a real number (e.g. "N days"), not a vague "a while".
- Tone reads as warm-but-teasing, not flat/robotic.

If either reply reads generic or corporate, revise the persona wording in Step 1 and re-run — don't move on until it reads right by ear.

- [ ] **Step 3: Commit in the `~/brain` repo**

`~/brain` has its own unrelated pending changes (`.DS_Store`, `bin/statusline-command.sh`, `inbox.md`, `kai/loops.md`) — stage **only** `persona.md`:

```bash
cd ~/brain
git add kai/persona.md
git commit -m "agentd: persona rewrite — more character, night-owl + machine-humor sections"
```

---

### Task 2: Masters deadline sentinel

**Files:**
- Modify: `agentic-os/src/agentic_os/noticer.py` (add `_scan_masters`, wire into `scan()`)
- Test: `agentic-os/tests/test_noticer.py` (add new test functions)

**Interfaces:**
- Consumes: `task_model.Task` fields `.tags: list[str]` and `.due: date | None` (already defined, `task_model.py:16-21`); `BrainStore.list(include_done=False) -> list[tuple[str, int, Task]]` (already defined, `brain.py:51-65`); `Finding(key: str, text: str, score: float, urgent: bool = False)` dataclass (`noticer.py:25-30`); `_slug(text: str) -> str` helper (`noticer.py:33-34`).
- Produces: `_scan_masters(store, today: date) -> list[Finding]`, folded into `scan()`'s existing aggregation. Nothing outside `noticer.py` needs to call it directly — `heartbeat.py`'s existing `run_tick` already consumes whatever `scan()` returns via `sync_open_loops` and the urgent-notification loop, unchanged.

- [ ] **Step 1: Write the failing tests**

Add to `agentic-os/tests/test_noticer.py` (uses the file's existing `NOW = datetime(2026, 7, 12, 12, 0)` constant, `_brain` fixture, and existing imports — no new imports needed):

```python
def test_masters_task_urgent_within_7_days(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=5)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] submit SOP draft !{due} #masters\n"
    )
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    masters_findings = [f for k, f in findings.items() if k.startswith("masters-")]
    assert masters_findings and masters_findings[0].urgent
    assert "submit SOP draft" in masters_findings[0].text
    assert "due in 5d" in masters_findings[0].text


def test_masters_task_not_urgent_beyond_7_days(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=20)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] pick recommenders !{due} #masters\n"
    )
    findings = [f for f in scan(BrainStore(brain), brain, NOW) if f.key.startswith("masters-")]
    assert findings and not findings[0].urgent


def test_masters_task_beyond_horizon_produces_no_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=45)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] far off thing !{due} #masters\n"
    )
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_masters_task_without_due_date_ignored(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "tasks" / "personal.md").write_text("- [ ] think about masters #masters\n")
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_non_masters_task_ignored(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=3)).isoformat()
    (brain / "tasks" / "personal.md").write_text(f"- [ ] renew passport !{due}\n")
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_overdue_masters_task_produces_no_masters_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() - timedelta(days=2)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] late thing !{due} #masters\n"
    )
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ~/agentic-os && uv run pytest tests/test_noticer.py -v -k masters`
Expected: all 6 new tests FAIL (`AttributeError` / `assert not any(...)` failing because `scan()` doesn't emit any `masters-*` keys yet, or a plain collection error if you reference `_scan_masters` directly — these tests only call `scan()`, so failures will show as the "urgent"/"in text" assertions failing since no `masters-*` findings exist at all).

- [ ] **Step 3: Implement `_scan_masters` and wire it into `scan()`**

In `agentic-os/src/agentic_os/noticer.py`, add these constants near the existing `WORK_KEY_DEATH` / `_STALE_DAYS_MIN` constants:

```python
_MASTERS_TAG = "masters"
_MASTERS_URGENT_DAYS = 7
_MASTERS_HORIZON_DAYS = 30
```

Add this function after `_scan_sentinels` and before `_scan_events`:

```python
def _scan_masters(store, today: date) -> list[Finding]:
    findings = []
    for _cat, _idx, task in store.list(include_done=False):
        if _MASTERS_TAG not in task.tags or task.due is None:
            continue
        days_left = (task.due - today).days
        if days_left < 0 or days_left > _MASTERS_HORIZON_DAYS:
            continue
        findings.append(
            Finding(
                f"masters-{_slug(task.text)}",
                f"masters: {task.text} due in {days_left}d ({task.due.isoformat()})",
                score=float(_MASTERS_HORIZON_DAYS - days_left),
                urgent=days_left <= _MASTERS_URGENT_DAYS,
            )
        )
    return findings
```

Update `scan()` to include it:

```python
def scan(
    store, brain_root: Path, now: datetime, events=()
) -> list[Finding]:
    today = now.date()
    return (
        _scan_projects(brain_root, today)
        + _scan_tasks(store, brain_root, today)
        + _scan_sentinels(now)
        + _scan_masters(store, today)
        + _scan_events(events, now)
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ~/agentic-os && uv run pytest tests/test_noticer.py -v`
Expected: all tests in the file PASS, including the 6 new `masters` ones.

- [ ] **Step 5: Run the full test suite**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: full suite PASSES (no count assumed here — read the actual pass count from output; if anything outside `test_noticer.py` fails, stop and investigate before continuing, it's unrelated to this change and should not be masked).

- [ ] **Step 6: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/noticer.py tests/test_noticer.py
git commit -m "feat: add #masters deadline sentinel to noticer.py

Mirrors the existing WORK_KEY_DEATH hard-sentinel pattern: surfaces
#masters-tagged tasks with a due date within 30 days, escalating to
urgent (immediate notification via heartbeat.py, unchanged) within 7
days. Reuses existing task_model tag/due parsing and store.list —
no new file conventions."
```

---

## Self-Review Notes

- **Spec coverage:** Part 1 (persona rewrite) → Task 1. Part 2 (Masters sentinel) → Task 2. Out-of-scope items (TTS, idle-nudge, auto-scheduling, evidence-based arguing) intentionally have no task — confirmed absent.
- **Placeholder scan:** no TBD/TODO; all code blocks are complete, runnable.
- **Type consistency:** `_scan_masters(store, today: date) -> list[Finding]` matches the signature style of its siblings (`_scan_tasks(store, brain_root, today)`, `_scan_sentinels(now)`); `Finding(key, text, score, urgent=...)` field order matches the dataclass exactly as used elsewhere in the file.
- Tasks are independent — either can be done first, and each is separately testable/committable.
