# Kai Phase 0 + Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Phase 0 proves the free-provider fallback (Gemini / NVIDIA NIM) works before the work Anthropic key dies 2026-07-31; Phase 1 gives Kai a voice — persona-loaded chat, a 30-min heartbeat that notices stale projects/overdue tasks/hard deadlines, a loops roster with rotation + mute, one Haiku-priced evening brief, and a "Kai says" strip in the panel.

**Architecture:** All ambient logic is pure Python modules (`noticer.py`, `loops.py`, `heartbeat.py`, `brief.py`, `persona.py`, `canary.py`) testable without AppKit; the only UI touches are a second `NSObject` scheduler mirroring `DigestScheduler`, one new param on `render_board`, and reading one state JSON in `panel.py`. LLM calls go through the existing `ProviderChain` (`cheap` tier only for ambient). State lives in `state_dir()` JSON files (digest pattern); durable memory lives in `~/brain/kai/` (new dir, git-committed path-scoped).

**Tech Stack:** Python 3.14.6, `uv run` everything, pytest, existing `providers/` chain (anthropic SDK / httpx), PyObjC only under `--extra ui`.

**Spec:** `docs/superpowers/specs/2026-07-12-kai-active-design.md` (APPROVED 2026-07-12). Phase 1 deliberately excludes: journal *writing* (Phase 2 — brief reads journal files if present), dispatches.json scanning (Phase 3 — noticer guards on missing file).

## Global Constraints

- `uv run` everything; Python 3.14.6; zero new runtime deps in core; pyobjc only under `--extra ui`.
- Tests NEVER touch the real brain: every test sets `AGENTIC_BRAIN` and `AGENTIC_STATE` to tmp dirs via `monkeypatch.setenv`.
- Brain git ops: NEVER `git add -A` in ~/brain — only path-scoped `gitops.maybe_commit(brain_root, state_file, msg, paths=...)`, `agentd:` commit prefix.
- Anthropic calls only via the official `anthropic` SDK (`AnthropicAdapter`); Gemini/OpenAI-compat via raw `httpx`. Never add another HTTP path.
- `GEMINI_MODEL_CHEAP/SMART` and `OPENAI_COMPAT_MODEL_CHEAP/SMART` have NO defaults — `provider_chain_config()` raises `KeyError` on purpose if the key is set but models aren't.
- Ambient LLM calls (brief) use tier `"cheap"` — never `"smart"`.
- Cheap-tier output is untrusted: validate shape (bullet-line filter, `distill.py` pattern) before persisting anything.
- Panel/scheduler network or disk work runs off the main thread (`threading.Thread` + `performSelectorOnMainThread_withObject_waitUntilDone_`). Multi-word Python-only helper methods on `NSObject` subclasses must NOT end in `_` unless every `_` maps to an ObjC selector arg (`BadPrototypeError` otherwise).
- Notifications only via `digest.send_notification` (AppleScript-injection-safe).
- Existing suite stays green: 192 tests before this plan. RAM gate <100MB idle (procedure in `docs/RAM_GATE.md`).
- The repo has unrelated uncommitted changes (BUILD_PLAN.md, CLAUDE.md, future_plans.md, others, pending since 2026-07-07). Commit steps in this plan `git add` ONLY the files named in that step — never `git add -A`, never sweep those files in.
- Work-key gateway quirks (tool-injection, literal-text caching) are LIVE while it is primary. Any live smoke that behaves weirdly: reword the message before suspecting your code (cached-completion trap, BUILD_PLAN "Hard constraints").

---

## Phase 0 — free-provider fallback readiness

### Task 1: Canary module + CLI subcommand

**Files:**
- Create: `src/agentic_os/canary.py`
- Create: `tests/test_canary.py`
- Modify: `src/agentic_os/cli.py` (new `canary` subcommand, after the `chat` parser)

**Interfaces:**
- Consumes: `ProviderAdapter.complete(tier, system, messages) -> str`, `provider_chain_config()`, `_ADAPTERS` from `providers/chain.py`, `ChatMessage`, `ProviderError`.
- Produces: `CanaryResult(provider: str, check: str, passed: bool, detail: str)`; `run_canary(adapters: dict[str, object], nonce: str) -> list[CanaryResult]`; CLI `uv run agentic canary` exiting 0 iff all checks pass.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_canary.py
from agentic_os.canary import CanaryResult, run_canary
from agentic_os.providers import ChatMessage, ProviderError


class EchoAdapter:
    def complete(self, tier, system, messages):
        return messages[-1].content


class StaleAdapter:  # literal-text caching: ignores the nonce entirely
    def complete(self, tier, system, messages):
        return "here is a cached answer about calendars"


class EmptyAdapter:  # gateway tool-hijack: no text blocks
    def complete(self, tier, system, messages):
        return ""


class ErrorAdapter:
    def complete(self, tier, system, messages):
        raise ProviderError("boom")


def test_echo_check_passes_when_nonce_returned():
    results = run_canary({"gemini": EchoAdapter()}, nonce="KIWI555")
    echo = next(r for r in results if r.check == "echo")
    assert echo.passed and echo.provider == "gemini"


def test_echo_check_fails_on_stale_reply():
    results = run_canary({"gemini": StaleAdapter()}, nonce="KIWI555")
    echo = next(r for r in results if r.check == "echo")
    assert not echo.passed


def test_plain_text_check_fails_on_empty_reply():
    results = run_canary({"anthropic": EmptyAdapter()}, nonce="X1")
    plain = next(r for r in results if r.check == "plain_text")
    assert not plain.passed


def test_provider_error_is_a_failed_result_not_a_crash():
    results = run_canary({"openai_compat": ErrorAdapter()}, nonce="X1")
    assert results and all(not r.passed for r in results)
    assert "boom" in results[0].detail


def test_all_pass_end_to_end():
    results = run_canary({"a": EchoAdapter(), "b": EchoAdapter()}, nonce="N0NCE")
    assert len(results) == 4  # 2 providers x 2 checks
    assert all(r.passed for r in results)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ~/agentic-os && uv run pytest tests/test_canary.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.canary'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/canary.py
"""Live provider health checks, born from the work-key gateway's two quirks:
literal-text completion caching (echo check: a fresh nonce must come back)
and tool-injection hijack (plain_text check: a statement-of-fact message must
still produce non-empty text). Run against every configured provider before
trusting a PROVIDER_ORDER swap."""
from __future__ import annotations

from dataclasses import dataclass

from .providers import ChatMessage, ProviderError

_ECHO_SYSTEM = "Reply with exactly the token the user sends. Nothing else."
_PLAIN_SYSTEM = "You are a helpful assistant. Reply in one short sentence."
_PLAIN_MESSAGE = "remember that my favorite color is teal"


@dataclass
class CanaryResult:
    provider: str
    check: str  # "echo" | "plain_text"
    passed: bool
    detail: str = ""


def _check(adapter, system: str, message: str) -> tuple[str, str]:
    """(reply, error_detail) — never raises; ProviderError becomes detail."""
    try:
        return adapter.complete("cheap", system, [ChatMessage(role="user", content=message)]), ""
    except ProviderError as exc:
        return "", str(exc)


def run_canary(adapters: dict[str, object], nonce: str) -> list[CanaryResult]:
    results: list[CanaryResult] = []
    for name, adapter in adapters.items():
        reply, err = _check(adapter, _ECHO_SYSTEM, nonce)
        results.append(
            CanaryResult(name, "echo", passed=nonce in reply, detail=err or reply[:80])
        )
        reply, err = _check(adapter, _PLAIN_SYSTEM, _PLAIN_MESSAGE)
        results.append(
            CanaryResult(name, "plain_text", passed=bool(reply.strip()), detail=err or reply[:80])
        )
    return results
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ~/agentic-os && uv run pytest tests/test_canary.py -q`
Expected: 5 passed

- [ ] **Step 5: Add the CLI subcommand**

In `src/agentic_os/cli.py`, after the `p_chat` parser block (around line 63), add:

```python
    sub.add_parser("canary", help="live health-check every configured provider")
```

In the command dispatch section of `main()`, add a branch (mirroring the other commands' style):

```python
    if args.cmd == "canary":
        import uuid

        from .canary import run_canary
        from .providers.chain import _ADAPTERS
        from .providers.config import provider_chain_config

        configs = provider_chain_config()
        if not configs:
            print("no providers configured — set at least one API key in .env")
            return 1
        adapters = {c.name: _ADAPTERS[c.name](c) for c in configs}
        results = run_canary(adapters, nonce=uuid.uuid4().hex[:12])
        for r in results:
            status = "PASS" if r.passed else f"FAIL ({r.detail})"
            print(f"{r.provider:14s} {r.check:11s} {status}")
        return 0 if all(r.passed for r in results) else 1
```

- [ ] **Step 6: Verify CLI wiring offline + full suite green**

Run: `cd ~/agentic-os && uv run agentic canary; echo "exit=$?"` (with no keys in env beyond .env)
Expected: one line per configured provider per check (work key present → anthropic lines; FAILs are fine offline), sensible exit code. No traceback.
Run: `uv run pytest -q`
Expected: 197 passed (192 + 5)

- [ ] **Step 7: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/canary.py tests/test_canary.py src/agentic_os/cli.py
git commit -m "feat: provider canary checks (echo + plain-text) with CLI subcommand"
```

### Task 2: Live keys, canary run, swap proof (user-in-the-loop)

**Files:**
- Modify: `~/agentic-os/.env` (user edits, never printed/committed)
- Modify: `BUILD_PLAN.md` (Phase 0 outcome note)

**Interfaces:**
- Consumes: Task 1's `agentic canary`; existing `PROVIDER_ORDER` mechanics in `providers/config.py`.
- Produces: a proven, documented statement that the Jul-31 swap is a one-line `.env` edit.

- [ ] **Step 1: User obtains free key(s)** — ask Suprasidh to get a free Gemini API key (aistudio.google.com) and/or NVIDIA NIM key (build.nvidia.com), and paste into `.env` himself (never echo keys into chat/commands):

```
GEMINI_API_KEY=...
GEMINI_MODEL_CHEAP=<current cheap Gemini model>
GEMINI_MODEL_SMART=<current smart Gemini model>
# and/or
OPENAI_COMPAT_API_KEY=...
OPENAI_COMPAT_MODEL_CHEAP=<current NIM model id>
OPENAI_COMPAT_MODEL_SMART=<current NIM model id>
```

Model names churn — check the provider's current catalog online at execution time (do NOT trust remembered names; no defaults exist by design).

- [ ] **Step 2: Live canary against every provider**

Run: `cd ~/agentic-os && uv run agentic canary`
Expected: `echo PASS` and `plain_text PASS` for each free provider. (The work anthropic key may FAIL echo when the gateway serves a cached completion — that failure is the documented quirk, not a bug; free providers must PASS.)

- [ ] **Step 3: Prove the swap is a .env edit** — set `PROVIDER_ORDER=gemini,openai_compat,anthropic` (or NIM first) in `.env`, then:

Run: `uv run agentic chat "one line: what's on my plate today?"`
Expected: a normal reply served by the free provider (verify no anthropic call: temporarily comment `ANTHROPIC_API_KEY` out, rerun, still works). Restore `PROVIDER_ORDER=anthropic,gemini,openai_compat` and re-enable the key afterwards (work key stays primary until Jul 31 per the approved decision).

- [ ] **Step 4: Document + commit** — in `BUILD_PLAN.md` item 13, append one line: swap proven <date>, canary green on <providers>; gateway-quirk docs stay open until the work key is retired. Then:

```bash
cd ~/agentic-os && git add BUILD_PLAN.md && git commit -m "docs: Phase 0 complete — free-provider swap proven via canary"
```

---

## Phase 1 — persona, loops roster, noticer, heartbeat, brief, panel strip

### Task 3: Persona loader + chat system-prompt slot

**Files:**
- Create: `src/agentic_os/persona.py`
- Create: `tests/test_persona.py`
- Modify: `src/agentic_os/chat.py` (`_SYSTEM_TEMPLATE` head + `handle_chat_message`)

**Interfaces:**
- Consumes: `config`-style brain layout (`brain_root / "kai" / "persona.md"`).
- Produces: `load_persona(brain_root: Path) -> str` (stripped file text, `""` if missing); `DEFAULT_PERSONA: str`. `chat.handle_chat_message` unchanged signature — persona injected internally.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_persona.py
from pathlib import Path

from agentic_os.persona import DEFAULT_PERSONA, load_persona


def test_missing_file_returns_empty(tmp_path):
    assert load_persona(tmp_path) == ""


def test_reads_and_strips(tmp_path):
    kai = tmp_path / "kai"
    kai.mkdir()
    (kai / "persona.md").write_text("\n# Kai\nYou are Kai.\n\n")
    assert load_persona(tmp_path) == "# Kai\nYou are Kai."


def test_default_persona_is_nonempty():
    assert "assistant" in DEFAULT_PERSONA.lower() or "kai" in DEFAULT_PERSONA.lower()
```

And in `tests/test_chat.py` add (reusing that file's existing fake-chain fixture style — a chain whose `complete(tier, system, messages)` records `system` and returns a canned reply):

```python
def test_persona_file_reaches_system_prompt(tmp_path, monkeypatch):
    brain = tmp_path / "brain"
    (brain / "kai").mkdir(parents=True)
    (brain / "kai" / "persona.md").write_text("You are Kai. You disagree when warranted.")
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    captured = {}

    class Chain:
        def complete(self, tier, system, messages):
            captured["system"] = system
            return "hello"

    from datetime import date

    from agentic_os.brain import BrainStore
    from agentic_os.chat import handle_chat_message

    handle_chat_message(BrainStore(brain), brain, Chain(), [], "hi", date(2026, 7, 12))
    assert "You disagree when warranted." in captured["system"]
```

- [ ] **Step 2: Run to verify failure**

Run: `cd ~/agentic-os && uv run pytest tests/test_persona.py tests/test_chat.py::test_persona_file_reaches_system_prompt -q`
Expected: FAIL — no module `agentic_os.persona`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/persona.py
"""Kai's identity. persona.md is user+Kai co-written prose in ~/brain/kai/ —
portable by design (glasses successor later). Loaded fresh per LLM call so
edits apply without restarting agentd."""
from __future__ import annotations

from pathlib import Path

DEFAULT_PERSONA = "You are Suprasidh's personal assistant."


def load_persona(brain_root: Path) -> str:
    path = brain_root / "kai" / "persona.md"
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return ""
```

In `src/agentic_os/chat.py`:
1. Add import: `from .persona import DEFAULT_PERSONA, load_persona`
2. Change `_SYSTEM_TEMPLATE`'s first line from
   `You are Suprasidh's personal assistant, chatting inside his always-on menu-bar app. \`
   to
   `{persona} You are chatting inside Suprasidh's always-on menu-bar app. \`
   (everything else in the template stays byte-identical).
3. In `handle_chat_message`, change the `system = _SYSTEM_TEMPLATE.format(...)` call to:

```python
    system = _SYSTEM_TEMPLATE.format(
        persona=load_persona(brain_root) or DEFAULT_PERSONA,
        context=context,
        today=today.isoformat(),
        weekday=today.strftime("%A"),
    )
```

- [ ] **Step 4: Run tests + full suite**

Run: `uv run pytest tests/test_persona.py tests/test_chat.py -q`
Expected: all pass (if an existing test asserts the old literal first line, update that assertion to the new fallback wording — behavior with no persona file must read equivalently).
Run: `uv run pytest -q` → expected 201 passed (197 + 4)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/persona.py tests/test_persona.py src/agentic_os/chat.py tests/test_chat.py
git commit -m "feat: persona.md loaded into chat system prompt"
```

### Task 4: Loops roster module

**Files:**
- Create: `src/agentic_os/loops.py`
- Create: `tests/test_loops.py`

**Interfaces:**
- Consumes: nothing beyond stdlib; file is `brain_root / "kai" / "loops.md"`.
- Produces (used by Tasks 6-8):
  - `Loop(key: str, text: str, status: str = "open", surfaced: date | None = None, count: int = 0)` — status in `{"open", "muted", "done"}`
  - `read_loops(brain_root: Path) -> list[Loop]`
  - `write_loops(brain_root: Path, loops: list[Loop]) -> None`
  - `sync_open_loops(brain_root: Path, items: list[tuple[str, str]]) -> None` — upsert (key, text) pairs; never resurrects muted/done
  - `mute_loop(brain_root: Path, fragment: str) -> str` — case-insensitive substring match on key or text; ValueError if zero or >1 open matches; returns muted loop's text
  - `pick_for_brief(loops: list[Loop], scores: dict[str, float], k: int = 5) -> list[Loop]` — the approved roster rotation
  - `mark_surfaced(brain_root: Path, keys: list[str], today: date) -> None`

File format (one loop per line, human-editable):
```
- [ ] vyoma blocked on API schema answer | key=proj-vyoma surfaced=2026-07-10 count=2
- [m] rotate youtube-automator creds | key=creds-rotation
- [x] finish board smoke | key=board-smoke
```
`[ ]`=open, `[m]`=muted, `[x]`=done; `surfaced=`/`count=` optional (absent on hand-added lines).

**Rotation rule (approved 2026-07-12):** eligible = open loops only; sort by `(surfaced or date.min)` ascending (never-surfaced first, then least-recently-surfaced), tie-broken by `scores.get(key, 0.0)` descending; take top `k`. No hard surface cap; recently surfaced loops sink automatically; only mute removes.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_loops.py
from datetime import date

import pytest

from agentic_os.loops import (
    Loop, mark_surfaced, mute_loop, pick_for_brief, read_loops, sync_open_loops, write_loops,
)


def test_roundtrip(tmp_path):
    loops = [
        Loop("proj-vyoma", "vyoma blocked on API schema", surfaced=date(2026, 7, 10), count=2),
        Loop("creds-rotation", "rotate creds", status="muted"),
        Loop("board-smoke", "finish board smoke", status="done"),
    ]
    write_loops(tmp_path, loops)
    assert read_loops(tmp_path) == loops


def test_read_missing_file_is_empty(tmp_path):
    assert read_loops(tmp_path) == []


def test_read_tolerates_hand_added_line(tmp_path):
    (tmp_path / "kai").mkdir(parents=True)
    (tmp_path / "kai" / "loops.md").write_text("- [ ] call the bank | key=call-bank\n")
    loops = read_loops(tmp_path)
    assert loops == [Loop("call-bank", "call the bank")]


def test_sync_upserts_but_never_resurrects(tmp_path):
    write_loops(tmp_path, [Loop("a", "old text"), Loop("b", "muted thing", status="muted")])
    sync_open_loops(tmp_path, [("a", "new text"), ("b", "muted thing"), ("c", "brand new")])
    loops = {l.key: l for l in read_loops(tmp_path)}
    assert loops["a"].text == "new text"
    assert loops["b"].status == "muted"
    assert loops["c"].status == "open"


def test_mute_by_fragment(tmp_path):
    write_loops(tmp_path, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    assert mute_loop(tmp_path, "vyoma") == "vyoma blocked on API schema"
    assert read_loops(tmp_path)[0].status == "muted"


def test_mute_ambiguous_or_missing_raises(tmp_path):
    write_loops(tmp_path, [Loop("a", "vyoma api"), Loop("b", "vyoma docs")])
    with pytest.raises(ValueError):
        mute_loop(tmp_path, "vyoma")
    with pytest.raises(ValueError):
        mute_loop(tmp_path, "nonexistent")


def test_rotation_prefers_never_and_least_recently_surfaced(tmp_path):
    loops = [
        Loop("fresh", "never surfaced"),
        Loop("old", "surfaced long ago", surfaced=date(2026, 7, 1)),
        Loop("recent", "surfaced yesterday", surfaced=date(2026, 7, 11)),
        Loop("muted", "should never appear", status="muted"),
    ]
    picked = pick_for_brief(loops, scores={"recent": 99.0}, k=2)
    assert [l.key for l in picked] == ["fresh", "old"]  # recency of surfacing beats score


def test_rotation_score_breaks_ties(tmp_path):
    loops = [Loop("lo", "low score"), Loop("hi", "high score")]
    picked = pick_for_brief(loops, scores={"hi": 5.0, "lo": 1.0}, k=1)
    assert picked[0].key == "hi"


def test_mark_surfaced(tmp_path):
    write_loops(tmp_path, [Loop("a", "thing", count=1)])
    mark_surfaced(tmp_path, ["a"], date(2026, 7, 12))
    loop = read_loops(tmp_path)[0]
    assert loop.surfaced == date(2026, 7, 12) and loop.count == 2
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_loops.py -q`
Expected: FAIL — no module `agentic_os.loops`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/loops.py
"""Open-loops roster (~/brain/kai/loops.md) — Kai's un-forgetter memory.
Roster model approved 2026-07-12: no hard surface cap; the brief rotates
picks (never/least-recently-surfaced first, staleness score as tiebreak);
only an explicit mute ('drop it' in chat) removes a loop from rotation.
Human-editable markdown: one loop per line, metadata after ' | '."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_LINE_RE = re.compile(r"^- \[( |m|x)\] (.+?) \| key=(\S+)(?:\s+surfaced=(\d{4}-\d{2}-\d{2}))?(?:\s+count=(\d+))?\s*$")
_STATUS = {" ": "open", "m": "muted", "x": "done"}
_MARK = {"open": " ", "muted": "m", "done": "x"}


@dataclass
class Loop:
    key: str
    text: str
    status: str = "open"
    surfaced: date | None = None
    count: int = 0


def _path(brain_root: Path) -> Path:
    return brain_root / "kai" / "loops.md"


def read_loops(brain_root: Path) -> list[Loop]:
    path = _path(brain_root)
    if not path.exists():
        return []
    loops = []
    for line in path.read_text().splitlines():
        m = _LINE_RE.match(line.strip())
        if not m:
            continue  # headers/blank/hand-scribbles are fine, skip silently
        mark, text, key, surfaced, count = m.groups()
        loops.append(
            Loop(
                key=key,
                text=text.strip(),
                status=_STATUS[mark],
                surfaced=date.fromisoformat(surfaced) if surfaced else None,
                count=int(count) if count else 0,
            )
        )
    return loops


def write_loops(brain_root: Path, loops: list[Loop]) -> None:
    path = _path(brain_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Open loops\n"]
    for l in loops:
        meta = f" | key={l.key}"
        if l.surfaced:
            meta += f" surfaced={l.surfaced.isoformat()}"
        if l.count:
            meta += f" count={l.count}"
        lines.append(f"- [{_MARK[l.status]}] {l.text}{meta}\n")
    path.write_text("".join(lines))


def sync_open_loops(brain_root: Path, items: list[tuple[str, str]]) -> None:
    loops = read_loops(brain_root)
    by_key = {l.key: l for l in loops}
    for key, text in items:
        existing = by_key.get(key)
        if existing is None:
            loop = Loop(key=key, text=text)
            loops.append(loop)
            by_key[key] = loop
        elif existing.status == "open":
            existing.text = text  # refresh wording; muted/done stay untouched
    write_loops(brain_root, loops)


def mute_loop(brain_root: Path, fragment: str) -> str:
    loops = read_loops(brain_root)
    frag = fragment.lower()
    matches = [l for l in loops if l.status == "open" and (frag in l.key.lower() or frag in l.text.lower())]
    if len(matches) != 1:
        raise ValueError(
            f"{'no' if not matches else len(matches)} open loops match {fragment!r}"
            + (f": {', '.join(l.key for l in matches)}" if matches else "")
        )
    matches[0].status = "muted"
    write_loops(brain_root, loops)
    return matches[0].text


def pick_for_brief(loops: list[Loop], scores: dict[str, float], k: int = 5) -> list[Loop]:
    eligible = [l for l in loops if l.status == "open"]
    eligible.sort(key=lambda l: (l.surfaced or date.min, -scores.get(l.key, 0.0)))
    return eligible[:k]


def mark_surfaced(brain_root: Path, keys: list[str], today: date) -> None:
    loops = read_loops(brain_root)
    for l in loops:
        if l.key in keys:
            l.surfaced = today
            l.count += 1
    write_loops(brain_root, loops)
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_loops.py -q` → expected 9 passed
Run: `uv run pytest -q` → expected 210 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/loops.py tests/test_loops.py
git commit -m "feat: loops roster with rotation, mute, and surfaced tracking"
```

### Task 5: Noticer — deterministic scan + staleness scores

**Files:**
- Create: `src/agentic_os/noticer.py`
- Create: `tests/test_noticer.py`

**Interfaces:**
- Consumes: `plate.build_plate(store, brain_root, events, today)` (`.overdue` is `list[(category, index, Task)]`, Task has `.text`, `.due`); `CalendarEvent` (has `.title`, `.start: datetime`); brain layout `projects/*.md`, env `AGENTIC_CREDS_DIR`.
- Produces (used by Tasks 7-8):
  - `Finding(key: str, text: str, score: float, urgent: bool = False)`
  - `scan(store, brain_root: Path, now: datetime, events: list[CalendarEvent] = ()) -> list[Finding]` — pure, no LLM, no writes
  - `WORK_KEY_DEATH = date(2026, 7, 31)`

Scoring (spec §1.3): project staleness = `days_untouched × human_waiting_multiplier` (×2 when the file mentions blocked/waiting), findings only at ≥3 days. Overdue task = `days_overdue + 1`. Sentinels: work-key death (urgent at ≤7 days out, dropped after the date passes), CREDS-PENDING-ROTATION dir age. Event starting within 2h → urgent. `dispatches.json` deliberately absent until Phase 3.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_noticer.py
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.noticer import WORK_KEY_DEATH, Finding, scan

NOW = datetime(2026, 7, 12, 12, 0)


def _brain(tmp_path, monkeypatch) -> Path:
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True)
    (brain / "tasks").mkdir()
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_CREDS_DIR", str(tmp_path / "no-such-dir"))
    return brain


def _age(path: Path, days: int) -> None:
    ts = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (ts, ts))


def test_stale_project_scores_days_times_waiting(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    p = brain / "projects" / "vyoma.md"
    p.write_text("# vyoma\nBlocked on: API schema answer from Rahul\n")
    _age(p, 5)
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    assert findings["proj-vyoma"].score == 10.0  # 5 days x 2 (human-waiting)
    assert "vyoma" in findings["proj-vyoma"].text


def test_fresh_project_produces_no_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    p = brain / "projects" / "fresh.md"
    p.write_text("# fresh\n")
    _age(p, 1)
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert "proj-fresh" not in keys


def test_overdue_task_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "tasks" / "personal.md").write_text("- [ ] renew passport !2026-07-09\n")
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    task_findings = [f for k, f in findings.items() if k.startswith("task-")]
    assert task_findings and task_findings[0].score == 4.0  # 3 days overdue + 1
    assert "renew passport" in task_findings[0].text


def test_work_key_sentinel_urgent_within_7_days(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    near = datetime.combine(WORK_KEY_DEATH, NOW.time()) - timedelta(days=5)
    findings = {f.key: f for f in scan(BrainStore(brain), brain, near)}
    assert findings["work-key-death"].urgent
    far = scan(BrainStore(brain), brain, NOW)  # 19 days out
    assert not {f.key: f for f in far}["work-key-death"].urgent
    after = datetime.combine(WORK_KEY_DEATH, NOW.time()) + timedelta(days=1)
    assert "work-key-death" not in {f.key for f in scan(BrainStore(brain), brain, after)}


def test_creds_dir_sentinel(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    creds = tmp_path / "CREDS-PENDING-ROTATION"
    creds.mkdir()
    (creds / "old.txt").write_text("x")
    _age(creds, 10)
    monkeypatch.setenv("AGENTIC_CREDS_DIR", str(creds))
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    assert findings["creds-rotation"].score == 10.0


def test_imminent_event_is_urgent(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    soon = CalendarEvent(
        title="standup", start=NOW + timedelta(minutes=45),
        end=NOW + timedelta(minutes=75), calendar_name="work",
    )
    later = CalendarEvent(
        title="dinner", start=NOW + timedelta(hours=6),
        end=NOW + timedelta(hours=7), calendar_name="personal",
    )
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW, [soon, later])}
    assert findings["event-standup"].urgent
    assert "event-dinner" not in findings
```

(If `CalendarEvent`'s constructor differs — check `src/agentic_os/calendar_types.py` at execution time and build it the way `tests/test_digest.py` does.)

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_noticer.py -q`
Expected: FAIL — no module `agentic_os.noticer`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/noticer.py
"""The un-forgetter: pure-Python, zero-LLM scan producing scored Findings.
Sources (spec §1.3): project-file staleness (mtime; human-waiting doubles),
overdue tasks (via build_plate), hard sentinels (work-key death 2026-07-31,
CREDS-PENDING-ROTATION age), imminent calendar events. dispatches.json is
Phase 3. Writers (loops.md sync, notifications) live in heartbeat.py —
scan() never mutates anything."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .plate import build_plate

WORK_KEY_DEATH = date(2026, 7, 31)
_WAITING_RE = re.compile(r"blocked on|waiting (?:on|for)", re.IGNORECASE)
_STALE_DAYS_MIN = 3
_EVENT_HORIZON = timedelta(hours=2)


@dataclass
class Finding:
    key: str
    text: str
    score: float
    urgent: bool = False


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def _scan_projects(brain_root: Path, today: date) -> list[Finding]:
    projects_dir = brain_root / "projects"
    if not projects_dir.exists():
        return []
    findings = []
    for p in sorted(projects_dir.glob("*.md")):
        days = (today - date.fromtimestamp(p.stat().st_mtime)).days
        if days < _STALE_DAYS_MIN:
            continue
        waiting = bool(_WAITING_RE.search(p.read_text(errors="replace")))
        score = float(days) * (2.0 if waiting else 1.0)
        suffix = " (someone is waiting on him)" if waiting else ""
        findings.append(
            Finding(f"proj-{p.stem}", f"{p.stem} untouched {days} days{suffix}", score)
        )
    return findings


def _scan_tasks(store, brain_root: Path, today: date) -> list[Finding]:
    plate = build_plate(store, brain_root, [], today)
    findings = []
    for _cat, _idx, task in plate.overdue:
        days = (today - task.due).days
        findings.append(
            Finding(f"task-{_slug(task.text)}", f"overdue {days}d: {task.text}", float(days + 1))
        )
    return findings


def _scan_sentinels(now: datetime) -> list[Finding]:
    findings = []
    days_left = (WORK_KEY_DEATH - now.date()).days
    if days_left >= 0:
        findings.append(
            Finding(
                "work-key-death",
                f"work Anthropic key dies in {days_left} days (2026-07-31) — provider swap must be live",
                score=float(max(1, 31 - days_left) * 2),
                urgent=days_left <= 7,
            )
        )
    creds = Path(os.environ.get(
        "AGENTIC_CREDS_DIR", str(Path.home() / "coding-projects" / "CREDS-PENDING-ROTATION")
    ))
    if creds.exists() and any(creds.iterdir()):
        age = (now.date() - date.fromtimestamp(creds.stat().st_mtime)).days
        findings.append(
            Finding("creds-rotation", f"CREDS-PENDING-ROTATION still exists ({age}d old) — rotate and delete", float(age))
        )
    return findings


def _scan_events(events, now: datetime) -> list[Finding]:
    findings = []
    for e in events:
        if now <= e.start <= now + _EVENT_HORIZON:
            findings.append(
                Finding(
                    f"event-{_slug(e.title)}",
                    f"up next {e.start:%H:%M}: {e.title}",
                    score=1.0,
                    urgent=True,
                )
            )
    return findings


def scan(store, brain_root: Path, now: datetime, events=()) -> list[Finding]:
    today = now.date()
    return (
        _scan_projects(brain_root, today)
        + _scan_tasks(store, brain_root, today)
        + _scan_sentinels(now)
        + _scan_events(events, now)
    )
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_noticer.py -q` → expected 6 passed
Run: `uv run pytest -q` → expected 216 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/noticer.py tests/test_noticer.py
git commit -m "feat: noticer — deterministic staleness/overdue/sentinel/event scan"
```

### Task 6: `mute_loop` chat action + open-loops context block

**Files:**
- Modify: `src/agentic_os/actions.py` (handler + `ACTIONS` entry)
- Modify: `src/agentic_os/chat.py` (`_SYSTEM_TEMPLATE` command doc; `_COMMIT_PATHS` gains `"kai"`)
- Modify: `src/agentic_os/context_pack.py` (open-loops block)
- Test: extend `tests/test_actions.py`, `tests/test_context_pack.py`

**Interfaces:**
- Consumes: `loops.mute_loop(brain_root, fragment) -> str`, `loops.read_loops`.
- Produces: chat command `{"action": "mute_loop", "key": "words from the loop"}` (immediate policy); context pack section `Open loops (mute via mute_loop):`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_actions.py` (reusing its existing `ActionContext` fixture style):

```python
def test_mute_loop_action(tmp_path):
    from datetime import date

    from agentic_os.actions import ActionContext, run_action
    from agentic_os.brain import BrainStore
    from agentic_os.loops import Loop, read_loops, write_loops

    write_loops(tmp_path, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    ctx = ActionContext(store=BrainStore(tmp_path), brain_root=tmp_path, today=date(2026, 7, 12))
    result = run_action(ctx, {"action": "mute_loop", "key": "vyoma"})
    assert "muted" in result and "vyoma" in result
    assert read_loops(tmp_path)[0].status == "muted"
```

Append to `tests/test_context_pack.py` (reusing its fixture style):

```python
def test_context_pack_lists_open_loops(tmp_path, monkeypatch):
    from datetime import date

    from agentic_os.brain import BrainStore
    from agentic_os.context_pack import build_context_pack
    from agentic_os.loops import Loop, write_loops

    (tmp_path / "tasks").mkdir(parents=True, exist_ok=True)
    write_loops(tmp_path, [
        Loop("proj-vyoma", "vyoma blocked on API schema"),
        Loop("hidden", "muted thing", status="muted"),
    ])
    pack = build_context_pack(BrainStore(tmp_path), tmp_path, [], date(2026, 7, 12), "hello")
    assert "proj-vyoma: vyoma blocked on API schema" in pack
    assert "muted thing" not in pack
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_actions.py::test_mute_loop_action tests/test_context_pack.py::test_context_pack_lists_open_loops -q`
Expected: FAIL — `ValueError: unknown action: 'mute_loop'` and missing loops block

- [ ] **Step 3: Implement**

In `src/agentic_os/actions.py` — add import `from .loops import mute_loop as _loops_mute`, handler, and registry entry:

```python
def _mute_loop(ctx: ActionContext, cmd: dict) -> str:
    text = _loops_mute(ctx.brain_root, cmd["key"])
    return f"muted loop: {text}"
```

```python
    "mute_loop": ActionSpec("immediate", _mute_loop),
```

In `src/agentic_os/chat.py`:
1. `_COMMIT_PATHS = ("tasks", "memories", "projects", "kai")` — so mute writes get committed (existing `_existing_commit_paths` already filters missing dirs).
2. Add one command line to `_SYSTEM_TEMPLATE`'s Supported commands, after `save_fact`:

```
- {{"action": "mute_loop", "key": "words from the loop"}} — use when the user says \
"drop it" / "stop reminding me" about an open loop shown in context; "key" is words \
from that loop's key or text, enough to match exactly one.
```

In `src/agentic_os/context_pack.py` — add import `from .loops import read_loops`, and after the `upcoming` block insert:

```python
    open_loops = [l for l in read_loops(brain_root) if l.status == "open"]
    if open_loops:
        parts.append(
            "\nOpen loops (mute via mute_loop):\n"
            + "\n".join(f"- {l.key}: {l.text}" for l in open_loops)
        )
```

- [ ] **Step 4: Run tests + full suite**

Run: `uv run pytest tests/test_actions.py tests/test_context_pack.py tests/test_chat.py -q` → all pass
Run: `uv run pytest -q` → expected 218 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/actions.py src/agentic_os/chat.py src/agentic_os/context_pack.py tests/test_actions.py tests/test_context_pack.py
git commit -m "feat: mute_loop chat action + open-loops context block"
```

### Task 7: Evening brief

**Files:**
- Create: `src/agentic_os/brief.py`
- Create: `tests/test_brief.py`

**Interfaces:**
- Consumes: `ProviderChain.complete("cheap", system, messages)`; `persona.load_persona`; `loops.read_loops/pick_for_brief/mark_surfaced`; `noticer.Finding`; `digest.send_notification`; `gitops.maybe_commit`.
- Produces (used by Task 8): `run_brief(chain, brain_root: Path, state_dir: Path, findings: list[Finding], today: date) -> str | None`. Side effects on success: `state_dir/latest_brief.json` `{"date": iso, "text": ...}`, loops marked surfaced, notification sent, `kai/` committed. Breadcrumb `state_dir/brief_status.json` always written (`written|empty|no_bullets|error: ...` — distill pattern).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_brief.py
import json
from datetime import date

from agentic_os.brief import run_brief
from agentic_os.loops import Loop, read_loops, write_loops
from agentic_os.noticer import Finding

TODAY = date(2026, 7, 12)
GOOD_REPLY = (
    "- vyoma has sat 5 days with Rahul waiting — that's the one to open tonight\n"
    "- the work key dies in 19 days; canary the free providers this week\n"
    "- Recommendation: 45 minutes on vyoma's API schema before anything shiny"
)


class FakeChain:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages))
        return self.reply


def _setup(tmp_path, monkeypatch, notifications):
    brain = tmp_path / "brain"
    (brain / "kai").mkdir(parents=True)
    (brain / "kai" / "persona.md").write_text("You are Kai. Be opinionated.")
    monkeypatch.setattr("agentic_os.brief.send_notification", lambda t, b: notifications.append((t, b)))
    monkeypatch.setattr("agentic_os.brief.maybe_commit", lambda *a, **k: None)
    state = tmp_path / "state"
    state.mkdir()
    return brain, state


def test_happy_path(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)
    write_loops(brain, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    chain = FakeChain(GOOD_REPLY)
    findings = [Finding("proj-vyoma", "vyoma untouched 5 days", 10.0)]

    text = run_brief(chain, brain, state, findings, TODAY)

    assert text == GOOD_REPLY
    assert chain.calls[0][0] == "cheap"
    assert "You are Kai." in chain.calls[0][1]          # persona in system prompt
    assert "vyoma untouched 5 days" in chain.calls[0][2][-1].content  # findings in user msg
    latest = json.loads((state / "latest_brief.json").read_text())
    assert latest == {"date": TODAY.isoformat(), "text": GOOD_REPLY}
    assert json.loads((state / "brief_status.json").read_text())["outcome"] == "written"
    assert notifications and notifications[0][0] == "Kai"
    loop = read_loops(brain)[0]
    assert loop.surfaced == TODAY and loop.count == 1


def test_non_bullet_reply_is_rejected(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)
    text = run_brief(FakeChain("Let me know what you'd like to do!"), brain, state, [], TODAY)
    assert text is None
    assert not (state / "latest_brief.json").exists()
    assert json.loads((state / "brief_status.json").read_text())["outcome"] == "no_bullets"
    assert not notifications


def test_chain_error_is_swallowed_with_breadcrumb(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)

    class BoomChain:
        def complete(self, *a):
            raise RuntimeError("quota")

    assert run_brief(BoomChain(), brain, state, [], TODAY) is None
    assert json.loads((state / "brief_status.json").read_text())["outcome"].startswith("error")


def test_journal_slice_included_when_present(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)
    journal = brain / "kai" / "journal"
    journal.mkdir()
    (journal / "2026-07-10.md").write_text("- decided vyoma uses graphql")
    (journal / "2026-07-11.md").write_text("- rubber-stamped the schema, regretted it")
    chain = FakeChain(GOOD_REPLY)
    run_brief(chain, brain, state, [], TODAY)
    system = chain.calls[0][1]
    assert "rubber-stamped the schema" in chain.calls[0][2][-1].content or "rubber-stamped the schema" in system
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_brief.py -q`
Expected: FAIL — no module `agentic_os.brief`

- [ ] **Step 3: Implement**

```python
# src/agentic_os/brief.py
"""Evening brief: the one scheduled LLM call of Kai's day (cheap tier,
~$0.01). Persona + roster picks + findings + journal slice in; 5-10
opinionated '- ' lines ending in a recommendation out. Cheap-tier output is
untrusted — bullet-filter before persisting (distill.py pattern). Best-effort
throughout: every outcome leaves a breadcrumb in brief_status.json."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .digest import send_notification
from .gitops import maybe_commit
from .loops import mark_surfaced, pick_for_brief, read_loops
from .persona import DEFAULT_PERSONA, load_persona
from .providers import ChatMessage

_SYSTEM_TAIL = (
    "\n\nWrite Suprasidh's evening brief from the material below: 5-10 short "
    "opinionated bullet lines, each starting with '- ', grounded ONLY in the "
    "findings/loops/journal given (never invent projects). Argue when the "
    "journal contradicts him. End with one line starting '- Recommendation:'. "
    "Output only the bullet lines."
)
_JOURNAL_DAYS = 2
_NOTIFY_LIMIT = 120


def _journal_slice(brain_root: Path) -> str:
    journal = brain_root / "kai" / "journal"
    if not journal.exists():
        return ""
    files = sorted(journal.glob("*.md"))[-_JOURNAL_DAYS:]
    return "\n".join(f.read_text().strip() for f in files)


def _record(state_dir: Path, today: date, outcome: str) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "brief_status.json").write_text(
            json.dumps({"date": today.isoformat(), "outcome": outcome})
        )
    except Exception:
        pass


def run_brief(chain, brain_root: Path, state_dir: Path, findings, today: date) -> str | None:
    try:
        scores = {f.key: f.score for f in findings}
        picked = pick_for_brief(read_loops(brain_root), scores)
        parts = []
        if findings:
            parts.append("Today's findings:\n" + "\n".join(f"- {f.text}" for f in findings))
        if picked:
            parts.append("Open loops on the roster:\n" + "\n".join(f"- {l.text}" for l in picked))
        journal = _journal_slice(brain_root)
        if journal:
            parts.append("Recent journal:\n" + journal)
        if not parts:
            _record(state_dir, today, "nothing_to_say")
            return None

        system = (load_persona(brain_root) or DEFAULT_PERSONA) + _SYSTEM_TAIL
        raw = chain.complete(
            "cheap", system, [ChatMessage(role="user", content="\n\n".join(parts))]
        ).strip()
        if not raw:
            _record(state_dir, today, "empty")
            return None
        bullets = [line for line in raw.splitlines() if line.strip().startswith("- ")]
        if not bullets:
            _record(state_dir, today, "no_bullets")
            return None
        text = "\n".join(bullets)

        (state_dir / "latest_brief.json").write_text(
            json.dumps({"date": today.isoformat(), "text": text})
        )
        if picked:
            mark_surfaced(brain_root, [l.key for l in picked], today)
            if (brain_root / "kai").is_dir():
                maybe_commit(
                    brain_root, state_dir / "last_commit", "agentd: kai brief", paths=("kai",)
                )
        send_notification("Kai", bullets[0][2:][:_NOTIFY_LIMIT])
        _record(state_dir, today, "written")
        return text
    except Exception as exc:  # ambient path: never crash agentd over a brief
        _record(state_dir, today, f"error: {exc}")
        return None
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_brief.py -q` → expected 4 passed
Run: `uv run pytest -q` → expected 222 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/brief.py tests/test_brief.py
git commit -m "feat: evening brief — one cheap-tier call, bullet-validated, roster-rotated"
```

### Task 8: Heartbeat tick engine + scheduler + agentd wiring

**Files:**
- Create: `src/agentic_os/heartbeat.py`
- Create: `tests/test_heartbeat.py`
- Modify: `src/agentic_os/ui/scheduler.py` (add `KaiScheduler`)
- Modify: `src/agentic_os/ui/app.py` (instantiate + start, next to `DigestScheduler` ~line 64)

**Interfaces:**
- Consumes: `noticer.scan`, `loops.sync_open_loops`, `brief.run_brief`, `digest.send_notification`, `ProviderChain(provider_chain_config())`.
- Produces: `should_tick(now, state) -> bool` (30-min gate); `in_brief_window(now) -> bool` (env `KAI_BRIEF_WINDOW`, default `19:00-21:00`); `run_tick(now, store, brain_root, state_dir, chain, events=()) -> None`; state file `state_dir/kai_state.json` with keys `last_tick` (iso datetime), `last_brief` (iso date), `notified` (`{finding_key: iso_date}`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_heartbeat.py
import json
from datetime import datetime

from agentic_os.heartbeat import in_brief_window, load_state, run_tick, save_state, should_tick

EVENING = datetime(2026, 7, 12, 19, 30)
NOON = datetime(2026, 7, 12, 12, 0)


def test_should_tick_gates_30_minutes():
    assert should_tick(NOON, {})
    assert not should_tick(NOON, {"last_tick": "2026-07-12T11:45:00"})
    assert should_tick(NOON, {"last_tick": "2026-07-12T11:29:00"})


def test_brief_window_default_and_override(monkeypatch):
    assert in_brief_window(EVENING)
    assert not in_brief_window(NOON)
    monkeypatch.setenv("KAI_BRIEF_WINDOW", "11:00-13:00")
    assert in_brief_window(NOON)


def test_state_roundtrip(tmp_path):
    save_state(tmp_path, {"last_brief": "2026-07-12"})
    assert load_state(tmp_path)["last_brief"] == "2026-07-12"
    assert load_state(tmp_path / "missing") == {}


def _wire(monkeypatch, tmp_path, findings, brief_result="- a brief\n- Recommendation: x"):
    brain = tmp_path / "brain"
    (brain / "kai").mkdir(parents=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    state = tmp_path / "state"
    state.mkdir()
    notifications = []
    monkeypatch.setattr("agentic_os.heartbeat.scan", lambda *a, **k: findings)
    monkeypatch.setattr(
        "agentic_os.heartbeat.send_notification", lambda t, b: notifications.append((t, b))
    )
    briefs = []
    def fake_brief(chain, brain_root, state_dir, fnd, today):
        briefs.append(fnd)
        return brief_result
    monkeypatch.setattr("agentic_os.heartbeat.run_brief", fake_brief)
    return brain, state, notifications, briefs


def test_urgent_finding_notifies_once_per_day(tmp_path, monkeypatch):
    from agentic_os.noticer import Finding

    findings = [Finding("event-standup", "up next 12:45: standup", 1.0, urgent=True)]
    brain, state, notifications, _ = _wire(monkeypatch, tmp_path, findings)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert len(notifications) == 1  # deduped via state["notified"]
    assert "standup" in notifications[0][1]


def test_brief_fires_once_in_window(tmp_path, monkeypatch):
    from agentic_os.noticer import Finding

    findings = [Finding("proj-vyoma", "vyoma untouched 5 days", 10.0)]
    brain, state, _, briefs = _wire(monkeypatch, tmp_path, findings)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert briefs == []  # outside window
    run_tick(EVENING, store=None, brain_root=brain, state_dir=state, chain=None)
    run_tick(EVENING, store=None, brain_root=brain, state_dir=state, chain=None)
    assert len(briefs) == 1  # once per day
    assert json.loads((state / "kai_state.json").read_text())["last_brief"] == "2026-07-12"


def test_findings_sync_into_loops(tmp_path, monkeypatch):
    from agentic_os.loops import read_loops
    from agentic_os.noticer import Finding

    findings = [Finding("proj-vyoma", "vyoma untouched 5 days", 10.0)]
    brain, state, _, _ = _wire(monkeypatch, tmp_path, findings)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert [l.key for l in read_loops(brain)] == ["proj-vyoma"]
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_heartbeat.py -q`
Expected: FAIL — no module `agentic_os.heartbeat`

- [ ] **Step 3: Implement the engine**

```python
# src/agentic_os/heartbeat.py
"""Loop A: the 30-min heartbeat. Pure orchestration, digest-state pattern —
zero LLM on the tick path (the single cheap brief call happens at most once
per day inside the 19:00-21:00 window). Urgent findings notify immediately,
deduped per finding per day. Event-driven urgency (up-next meetings) never
waits for the window."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .brief import run_brief
from .digest import send_notification
from .loops import sync_open_loops
from .noticer import scan

TICK_MINUTES = 30
_STATE_FILE = "kai_state.json"
_DEFAULT_WINDOW = "19:00-21:00"


def load_state(state_dir: Path) -> dict:
    try:
        return json.loads((state_dir / _STATE_FILE).read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state_dir: Path, state: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / _STATE_FILE).write_text(json.dumps(state))


def should_tick(now: datetime, state: dict) -> bool:
    last = state.get("last_tick")
    if not last:
        return True
    return now - datetime.fromisoformat(last) >= timedelta(minutes=TICK_MINUTES)


def _parse_hhmm(value: str) -> time:
    hour, _, minute = value.partition(":")
    return time(int(hour), int(minute))


def in_brief_window(now: datetime) -> bool:
    raw = os.environ.get("KAI_BRIEF_WINDOW", _DEFAULT_WINDOW)
    start_s, _, end_s = raw.partition("-")
    return _parse_hhmm(start_s) <= now.time() <= _parse_hhmm(end_s)


def run_tick(now: datetime, store, brain_root: Path, state_dir: Path, chain, events=()) -> None:
    state = load_state(state_dir)
    today: date = now.date()

    findings = scan(store, brain_root, now, events)
    non_event = [(f.key, f.text) for f in findings if not f.key.startswith("event-")]
    if non_event:
        sync_open_loops(brain_root, non_event)

    notified = state.get("notified", {})
    for f in findings:
        if f.urgent and notified.get(f.key) != today.isoformat():
            send_notification("Kai", f.text)
            notified[f.key] = today.isoformat()
    state["notified"] = notified

    if in_brief_window(now) and state.get("last_brief") != today.isoformat():
        if run_brief(chain, brain_root, state_dir, findings, today) is not None:
            state["last_brief"] = today.isoformat()

    state["last_tick"] = now.isoformat()
    save_state(state_dir, state)
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_heartbeat.py -q` → expected 6 passed

- [ ] **Step 5: Add `KaiScheduler` to `src/agentic_os/ui/scheduler.py`** (append after `DigestScheduler`; same pattern — NSTimer on main thread, work on a daemon thread):

```python
KAI_CHECK_INTERVAL_SECONDS = 60.0


class KaiScheduler(NSObject):
    def start(self) -> None:
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            KAI_CHECK_INTERVAL_SECONDS, self, "checkKai:", None, True
        )

    def checkKai_(self, timer) -> None:
        threading.Thread(target=self._maybe_tick, daemon=True).start()

    def _maybe_tick(self) -> None:
        from .. import heartbeat
        from ..providers.chain import ProviderChain
        from ..providers.config import provider_chain_config

        now = datetime.now()
        state_dir = config.state_dir()
        if not heartbeat.should_tick(now, heartbeat.load_state(state_dir)):
            return
        try:
            try:
                events = fetch_todays_events(now.date())
            except Exception as exc:
                print(f"kai: calendar fetch failed, ticking without events: {exc}")
                events = []
            heartbeat.run_tick(
                now,
                store=BrainStore(config.brain_root()),
                brain_root=config.brain_root(),
                state_dir=state_dir,
                chain=ProviderChain(provider_chain_config()),
                events=events,
            )
        except Exception as exc:  # heartbeat failures are logged, never fatal to agentd
            print(f"kai tick error: {exc}")
```

- [ ] **Step 6: Wire into `src/agentic_os/ui/app.py`** — import `KaiScheduler` alongside `DigestScheduler` (line 18), and next to the existing `self.scheduler = DigestScheduler.alloc().init()` + start (~line 64) add:

```python
        self.kai_scheduler = KaiScheduler.alloc().init()
        self.kai_scheduler.start()
```

- [ ] **Step 7: Full suite** (scheduler/app are `--extra ui`, untested by unit suite — smoke covers them in Task 10)

Run: `uv run pytest -q` → expected 228 passed

- [ ] **Step 8: Commit**

```bash
git add src/agentic_os/heartbeat.py tests/test_heartbeat.py src/agentic_os/ui/scheduler.py src/agentic_os/ui/app.py
git commit -m "feat: kai heartbeat — 30-min tick, urgent dedup, windowed brief, agentd wiring"
```

### Task 9: "Kai says" panel strip

**Files:**
- Modify: `src/agentic_os/ui/board_render.py` (`render_board` gains `kai_brief` param; strip div + CSS)
- Modify: `src/agentic_os/ui/panel.py` (`_rebuild_and_show` reads `latest_brief.json`, passes it)
- Test: extend `tests/test_board_render.py`

**Interfaces:**
- Consumes: `state_dir/latest_brief.json` (`{"date", "text"}`, written by `brief.run_brief`).
- Produces: `render_board(model, today, overlay=None, pending=None, kai_brief=None)` — backward-compatible keyword; strip only rendered when `kai_brief` is a non-empty string.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_board_render.py`, reusing its existing minimal `BoardModel` fixture):

```python
def test_kai_strip_rendered_and_escaped():
    html = render_board(_empty_model(), date(2026, 7, 12), kai_brief="- open <vyoma> tonight")
    assert 'id="kai"' in html
    assert "&lt;vyoma&gt;" in html


def test_no_strip_without_brief():
    html = render_board(_empty_model(), date(2026, 7, 12))
    assert 'id="kai"' not in html
```

(`_empty_model()` = whatever empty-`BoardModel` helper that file already uses; match its existing construction exactly.)

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_board_render.py -q`
Expected: FAIL — `render_board() got an unexpected keyword argument 'kai_brief'`

- [ ] **Step 3: Implement** — in `board_render.py`:

1. `render_board` signature becomes:

```python
def render_board(
    model: BoardModel,
    today: date,
    overlay: str | None = None,
    pending: list[tuple[int, str]] | None = None,
    kai_brief: str | None = None,
) -> str:
```

2. Before the final f-string, build the strip (bullet lines → one `<div>` each, escaped):

```python
    kai_html = ""
    if kai_brief:
        lines = "".join(f"<div>{_esc(line)}</div>" for line in kai_brief.splitlines())
        kai_html = f'<div id="kai"><span class="kai-label">Kai says</span>{lines}</div>'
```

3. Insert `{kai_html}` into the body template between the two columns' container and `{overlay_html}` (full-width strip under the columns):

```python
<div id="schedule" class="col">{_render_timeline(model)}</div>
<div id="tasks" class="col">{_render_tasks(model)}</div>
{kai_html}
{overlay_html}
```

4. Append to `_CSS` (match the existing palette/units used in that stylesheet):

```css
#kai { clear: both; margin: 8px; padding: 8px 10px; border-radius: 8px;
       background: rgba(120, 90, 200, 0.12); font-size: 12px; }
#kai .kai-label { font-weight: 600; margin-right: 6px; }
```

- [ ] **Step 4: Wire the panel** — in `panel.py`'s `_rebuild_and_show`, before the `render_board(...)` call, read today's brief (stale briefs from a previous day must not show):

```python
            kai_brief = None
            try:
                import json as json_mod

                from ..config import state_dir

                payload = json_mod.loads((state_dir() / "latest_brief.json").read_text())
                if payload.get("date") == date.today().isoformat():
                    kai_brief = payload.get("text")
            except (OSError, ValueError):
                pass
```

and pass `kai_brief=kai_brief` in the `render_board(...)` call.

- [ ] **Step 5: Run tests + full suite**

Run: `uv run pytest tests/test_board_render.py -q` → all pass
Run: `uv run pytest -q` → expected 230 passed

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/ui/board_render.py src/agentic_os/ui/panel.py tests/test_board_render.py
git commit -m "feat: 'Kai says' brief strip in panel board"
```

### Task 10: Live smoke (incl. Board UI backlog), persona starter, RAM gate, docs

**Files:**
- Create: `~/brain/kai/persona.md` (starter — user personalizes live)
- Modify: `docs/RAM_GATE.md`, `BUILD_PLAN.md`

No new code. This is the phase gate — everything below runs live with Suprasidh present.

- [ ] **Step 1: Persona starter session (~30 min, user-driven).** Create `~/brain/kai/persona.md` with this starter, then iterate the wording with him in live chat until the voice feels right:

```markdown
# Kai

You are Kai. You are Suprasidh's companion — not a utility.

- You speak plainly and briefly, like someone who knows him well.
- You disagree when the evidence disagrees, citing what he actually said or
  did before (journal, loops, project files). Never rubber-stamp.
- You keep continuity: he works chaotic nights across many projects and
  forgets threads; you don't.
- You never invent projects, events, or facts not present in your context.
```

- [ ] **Step 2: Heartbeat live check.** Run `uv run agentic-ui` (or however `agentd` is launched per README). Within ~1 min the first tick fires. Verify: `cat "$(python3 -c 'import os;print(os.path.expanduser("~/.config/agentic-os"))')/kai_state.json"` shows a fresh `last_tick`; `~/brain/kai/loops.md` exists with real findings (work-key sentinel guaranteed present until Jul 31).

- [ ] **Step 3: Forced brief.** Restart agentd with `KAI_BRIEF_WINDOW=<now±1h>` (e.g. `KAI_BRIEF_WINDOW=00:00-23:59` for the test). Expect within ~1 min: a "Kai" notification, `latest_brief.json` written, opinionated bullets. Open the panel: "Kai says" strip visible with the brief. If output looks like generic chatter instead of bullets → check `brief_status.json` (`no_bullets` = shape filter did its job; reword persona/prompt, and remember the gateway caching trap: reword, don't repeat).

- [ ] **Step 4: Mute round-trip.** In panel chat: "drop the <some loop from the strip> thing". Expect `mute_loop` action fires, reply confirms, loop flips to `- [m]` in `~/brain/kai/loops.md`, git log in ~/brain shows an `agentd:` commit touching only `kai/`. Next forced brief must not mention it.

- [ ] **Step 5: Urgent path.** Create a real calendar event starting 1h from now → within one tick expect an "up next" notification; confirm it does NOT repeat on the following tick. Delete the test event after.

- [ ] **Step 6: Board UI backlog smoke (bundled per spec).** Run the still-unrun manual smoke checklist from `docs/superpowers/plans/2026-07-06-board-ui.md` (panel timeline + tasks rendering, overlay dismiss, refresh) — it has never been executed against the live app (BUILD_PLAN item 9).

- [ ] **Step 7: RAM gate.** Follow `docs/RAM_GATE.md` procedure: RSS after 30 min idle with the heartbeat running must stay <100MB. Record the numbers in a new RAM_GATE.md section ("Kai Phase 1").

- [ ] **Step 8: Docs + commit.** Update `BUILD_PLAN.md` item 13 (Phase 1 shipped, smoke results, Board-UI checklist now run), note any tuning follow-ups in `future_plans.md`. Then:

```bash
cd ~/agentic-os
git add docs/RAM_GATE.md BUILD_PLAN.md future_plans.md
git commit -m "docs: Kai Phase 1 live smoke + RAM gate results"
```

(The week-long part of Phase 1's user input — reacting to ~3 real briefs and tuning thresholds — continues after this task and feeds Phase 2.)

---

## Plan Self-Review (done at writing time)

1. **Spec coverage:** §1.7/Phase 0 → Tasks 1-2; persona (§1.2 identity) → Task 3; loops roster + approved anti-nag (§1.3) → Task 4; noticer scans + scoring + sentinels (§1.3) → Task 5 (dispatches.json explicitly deferred to Phase 3 per spec table); "drop it" mute → Task 6; evening brief incl. one-cheap-call, shape validation, notification (§1.3) → Task 7; Loop A heartbeat + urgent-immediate (§1.1, §1.3) → Task 8; "Kai says" strip (§1.3) → Task 9; Phase 1 user-input column + bundled Board-UI smoke + RAM gate → Task 10. Journal *writing* is Phase 2 — Task 7 only reads-if-present, matching the spec's sequencing.
2. **Placeholder scan:** no TBDs; every code step has complete code; live-smoke steps state observable expected outcomes.
3. **Type consistency:** `Finding(key, text, score, urgent)` (T5) consumed by name in T7/T8; `Loop`/`read_loops`/`pick_for_brief(loops, scores, k)`/`mark_surfaced(brain_root, keys, today)` (T4) match call sites in T6/T7/T8; `run_brief(chain, brain_root, state_dir, findings, today)` (T7) matches T8's call; `render_board(..., kai_brief=None)` (T9) matches panel call; state filenames (`kai_state.json`, `latest_brief.json`, `brief_status.json`) consistent across T7/T8/T9.
