# Kai Panel v2 (Chat-Default + Aurora UI) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Plain text in the ⌥Space panel talks to Kai (markered text still captures instantly), her replies render formatted, and the panel itself becomes the signed-off v5 aurora/nucleus interface wired to real data and the real LLM.

**Architecture:** A pure `route_input` dispatcher decides plate/confirm/capture/chat from input text (capture requires explicit `!date`/`@client`/`#tag` grammar). The aurora shell HTML loads into the WKWebView **once** per panel lifetime; all subsequent data (schedule, tasks, Kai's line, pending confirms) flows in as JSON through a JS `applyState()` bridge so the WebGL shader never restarts. Input moves from the NSTextField into the page (`#say`), returning through the existing `board` script-message handler.

**Tech Stack:** Python 3.12, PyObjC (AppKit/WebKit), raw WebGL fragment shader (no three.js, no new deps), pytest.

**Spec:** `docs/superpowers/specs/2026-07-15-kai-chat-default-aurora-panel-design.md`

## Global Constraints

- Repo: `~/agentic-os`. Run tests with `.venv/bin/pytest -q` from the repo root. Full suite green (264+ tests) before every commit.
- No new runtime dependencies. The shader is raw WebGL in the page — three.js is explicitly rejected.
- **PyObjC selector rules (violations fail at import time or silently no-op):** an `NSObject` subclass method dispatched via ObjC needs one trailing underscore per argument (`applyState_(self, payload)`); internal underscores also count toward selector arity, so multi-word Python-only helpers must have **no** trailing underscore (`_rebuild_and_push`); `performSelectorOnMainThread_withObject_waitUntilDone_` must receive a **bound method**, never a string selector name.
- All user/model text is HTML-escaped **before** any markdown emphasis restoration. No unescaped text ever reaches `innerHTML`.
- `evaluateJavaScript_completionHandler_` is main-thread-only. Worker threads hop via `performSelectorOnMainThread_withObject_waitUntilDone_` with a bound method.
- RAM budget: agentd RSS under 200MB (re-measured in Task 7).
- The work-key gateway sometimes returns empty/stale/system-prompt-ignoring replies (documented in CLAUDE.md). During live checks, reword the message before concluding code is broken.

---

### Task 1: `looks_like_capture` predicate

**Files:**
- Modify: `src/agentic_os/parser.py` (append after `parse_capture`)
- Test: `tests/test_parser.py` (append)

**Interfaces:**
- Consumes: nothing new.
- Produces: `looks_like_capture(raw: str) -> bool` — True iff the text contains explicit capture grammar: a `!date` token (`!YYYY-MM-DD`, `!today`, `!tonight`, `!tomorrow`, `!<weekday>`), `@client`, or `#tag`. Bare date words ("tomorrow") deliberately do NOT count — `parse_capture` accepts them, but as a *router* signal they'd hijack sentences like "what's on tomorrow". Task 2 depends on this exact name and signature.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_parser.py`:

```python
from agentic_os.parser import looks_like_capture


def test_looks_like_capture_bang_dates():
    assert looks_like_capture("rotate creds !2026-07-31")
    assert looks_like_capture("call mom !today")
    assert looks_like_capture("gym !tonight")
    assert looks_like_capture("submit SOP !tomorrow")
    assert looks_like_capture("standup notes !friday")
    assert looks_like_capture("PAY RENT !Monday")  # case-insensitive


def test_looks_like_capture_client_and_tag():
    assert looks_like_capture("send invoice @acme")
    assert looks_like_capture("draft outline #work")
    assert looks_like_capture("ship it @acme #freelance !friday")


def test_looks_like_capture_rejects_plain_chat():
    assert not looks_like_capture("buy milk")
    assert not looks_like_capture("what's on tomorrow")  # bare word, no bang
    assert not looks_like_capture("remind me to sleep today")  # bare word, no bang
    assert not looks_like_capture("how are you?")
    assert not looks_like_capture("")
    assert not looks_like_capture("!notadate")  # bang without a recognized token
    assert not looks_like_capture("email 100! done")  # bang not prefixing a token
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest -q tests/test_parser.py -k looks_like_capture`
Expected: FAIL — `ImportError: cannot import name 'looks_like_capture'`

- [ ] **Step 3: Implement**

Append to `src/agentic_os/parser.py`:

```python
_CAPTURE_MARKER_RE = re.compile(
    r"!(\d{4}-\d{2}-\d{2}|today|tonight|tomorrow"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|[@#][\w-]+",
    re.I,
)


def looks_like_capture(raw: str) -> bool:
    """True iff the text carries explicit capture grammar: a !date token,
    @client, or #tag. Bare date words don't count — as a router signal they
    would hijack ordinary sentences ("what's on tomorrow")."""
    return bool(_CAPTURE_MARKER_RE.search(raw))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest -q tests/test_parser.py`
Expected: all PASS (new + pre-existing parser tests)

- [ ] **Step 5: Full suite + commit**

```bash
.venv/bin/pytest -q
git add src/agentic_os/parser.py tests/test_parser.py
git commit -m "feat: looks_like_capture — explicit capture-grammar predicate"
```

---

### Task 2: `route_input` dispatcher, panel uses it (chat becomes the default)

**Files:**
- Create: `src/agentic_os/routing.py`
- Modify: `src/agentic_os/ui/panel.py:115-144` (`controlTextDidEndEditing_`), `src/agentic_os/ui/panel.py:42` (placeholder)
- Test: `tests/test_routing.py` (new)

**Interfaces:**
- Consumes: `looks_like_capture(raw: str) -> bool` from Task 1.
- Produces: `route_input(raw: str, pending_count: int) -> tuple[str, str]` returning `(kind, payload)` with `kind ∈ {"noop", "plate", "confirm", "confirm_ambiguous", "capture", "chat"}`. Task 6 re-uses the same function for input arriving from the aurora page.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_routing.py`:

```python
from agentic_os.routing import route_input


def test_empty_and_whitespace_are_noop():
    assert route_input("", 0) == ("noop", "")
    assert route_input("   ", 0) == ("noop", "")


def test_plate_command():
    assert route_input("/plate", 0) == ("plate", "")


def test_confirm_only_with_single_pending():
    assert route_input("yes", 1) == ("confirm", "")
    assert route_input("OK", 1) == ("confirm", "")
    assert route_input("yes", 2) == ("confirm_ambiguous", "")
    # no pending: "yes" is just a message to Kai
    assert route_input("yes", 0) == ("chat", "yes")


def test_question_prefix_is_explicit_chat():
    assert route_input("?what did we do today", 0) == ("chat", "what did we do today")
    assert route_input("?  ", 0) == ("noop", "")
    # ?-prefix wins even when the text carries capture markers
    assert route_input("?did I finish the @acme invoice", 0) == (
        "chat", "did I finish the @acme invoice"
    )


def test_markered_text_captures():
    assert route_input("rotate creds !2026-07-31", 0) == (
        "capture", "rotate creds !2026-07-31"
    )
    assert route_input("send invoice @acme", 1) == ("capture", "send invoice @acme")
    assert route_input("outline #work !friday", 0) == ("capture", "outline #work !friday")


def test_plain_text_defaults_to_chat():
    assert route_input("buy milk", 0) == ("chat", "buy milk")
    assert route_input("hi who u", 0) == ("chat", "hi who u")
    assert route_input("move the smoke event to 4pm", 0) == (
        "chat", "move the smoke event to 4pm"
    )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest -q tests/test_routing.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.routing'`

- [ ] **Step 3: Implement**

Create `src/agentic_os/routing.py`:

```python
# src/agentic_os/routing.py
"""Pure input router for the panel. Chat is the default; capture requires
explicit grammar (see parser.looks_like_capture). No AppKit imports here."""
from __future__ import annotations

from .parser import looks_like_capture


def route_input(raw: str, pending_count: int) -> tuple[str, str]:
    """Returns (kind, payload).

    kind: "noop" | "plate" | "confirm" | "confirm_ambiguous" | "capture" | "chat"
    """
    text = raw.strip()
    if not text:
        return ("noop", "")
    if text == "/plate":
        return ("plate", "")
    if text.lower() in ("yes", "ok") and pending_count:
        return ("confirm", "") if pending_count == 1 else ("confirm_ambiguous", "")
    if text.startswith("?"):
        question = text[1:].strip()
        return ("chat", question) if question else ("noop", "")
    if looks_like_capture(text):
        return ("capture", text)
    return ("chat", text)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest -q tests/test_routing.py`
Expected: PASS (all)

- [ ] **Step 5: Wire the panel through the router**

In `src/agentic_os/ui/panel.py`, replace the body of `controlTextDidEndEditing_` (currently lines 115-144) with:

```python
    def controlTextDidEndEditing_(self, notification):
        # Only submit on Return — end-of-editing also fires on Tab/click-away,
        # which would otherwise resubmit stale text when the panel hides.
        movement = notification.userInfo().get("NSTextMovement")
        if movement != _NSReturnTextMovement:
            return
        raw = self.input.stringValue()
        self.input.setStringValue_("")
        self._dispatch(raw)

    def _dispatch(self, raw: str) -> None:
        from ..routing import route_input

        kind, payload = route_input(raw, len(self.pending_actions))
        if kind == "plate":
            self.refreshBoard_(None)
        elif kind == "confirm":
            self._start_confirm(self.pending_actions[0].id)
        elif kind == "confirm_ambiguous":
            self._reload_with_overlay(
                "multiple proposals pending — use the Confirm buttons"
            )
        elif kind == "capture":
            threading.Thread(
                target=self._capture_, args=(payload,), daemon=True
            ).start()
        elif kind == "chat":
            self._reload_with_overlay("thinking…")
            threading.Thread(
                target=self._chat_, args=(payload,), daemon=True
            ).start()
```

And change the placeholder at line 42 to:

```python
        self.input.setPlaceholderString_("talk to me — !date @client #tag saves a task")
```

- [ ] **Step 6: Full suite + commit**

```bash
.venv/bin/pytest -q
git add src/agentic_os/routing.py tests/test_routing.py src/agentic_os/ui/panel.py
git commit -m "feat: chat-default routing — plain text talks to Kai, markers capture"
```

---

### Task 3: shared markdown line renderer, replies render formatted

**Files:**
- Create: `src/agentic_os/ui/text_render.py`
- Modify: `src/agentic_os/ui/board_render.py:82-93` (`_brief_line` and regexes move out), `:170` (overlay body)
- Test: `tests/test_text_render.py` (new), `tests/test_board_render.py` (append)

**Interfaces:**
- Consumes: nothing new.
- Produces: `render_md_line(line: str) -> str` (escape → `- `→`•` → `**`→`<strong>` → `*`→`<em>`) and `render_md_block(text: str) -> str` (one `<div>` per source line; blank lines become `<div><br></div>` so paragraph gaps survive). Tasks 5-6 render Kai's line through `render_md_block`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_text_render.py`:

```python
from agentic_os.ui.text_render import render_md_block, render_md_line


def test_bold_and_em_render():
    assert render_md_line("**big** and *small*") == (
        "<strong>big</strong> and <em>small</em>"
    )


def test_bullet_becomes_dot():
    assert render_md_line("- rotate creds") == "• rotate creds"


def test_escapes_before_emphasis():
    assert render_md_line("<script>alert(1)</script>") == (
        "&lt;script&gt;alert(1)&lt;/script&gt;"
    )
    # emphasis still applies to escaped text
    assert render_md_line("**<b>**") == "<strong>&lt;b&gt;</strong>"


def test_block_one_div_per_line_blankline_preserved():
    assert render_md_block("**a**\n\n- b") == (
        "<div><strong>a</strong></div><div><br></div><div>• b</div>"
    )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest -q tests/test_text_render.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.ui.text_render'`

- [ ] **Step 3: Implement**

Create `src/agentic_os/ui/text_render.py`:

```python
# src/agentic_os/ui/text_render.py
"""Markdown-lite -> safe HTML for Kai's text. Escape first, then restore
inline emphasis, so ** / * never display literally and raw HTML never
reaches innerHTML. No AppKit/WebKit imports here."""
from __future__ import annotations

import html as html_mod
import re

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_EM_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def render_md_line(line: str) -> str:
    escaped = html_mod.escape(str(line))
    if escaped.startswith("- "):
        escaped = "• " + escaped[2:]
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    return _EM_RE.sub(r"<em>\1</em>", escaped)


def render_md_block(text: str) -> str:
    return "".join(
        f"<div>{render_md_line(line) or '<br>'}</div>" for line in text.splitlines()
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest -q tests/test_text_render.py`
Expected: PASS (all)

- [ ] **Step 5: Write the failing board_render test (formatted overlay)**

Append to `tests/test_board_render.py` (follow the file's existing pattern for building a minimal `BoardModel` — there are existing tests that construct one; reuse their helper/fixture):

```python
def test_overlay_renders_markdown_not_raw(minimal_model):
    html = render_board(minimal_model, date.today(), overlay="**done** and *noted*")
    assert "<strong>done</strong>" in html
    assert "<em>noted</em>" in html
    assert "**" not in html
```

(If the file has no shared fixture, construct the same minimal `BoardModel` its other tests use inline.)

Run: `.venv/bin/pytest -q tests/test_board_render.py -k overlay_renders_markdown`
Expected: FAIL — raw `**done**` present

- [ ] **Step 6: Point board_render at the shared renderer**

In `src/agentic_os/ui/board_render.py`:

1. Delete `_BOLD_RE`, `_EM_RE`, and `_brief_line` (lines 82-93).
2. Add import: `from .text_render import render_md_block, render_md_line`
3. In `render_board`, replace the two call sites:

```python
    # overlay body (was: body = _esc(overlay) if overlay is not None else "")
    body = render_md_block(overlay) if overlay is not None else ""
```

```python
    # kai brief lines (was: f"<div>{_brief_line(line)}</div>" ...)
    lines = "".join(
        f"<div>{render_md_line(line)}</div>" for line in kai_brief.splitlines()
    )
```

- [ ] **Step 7: Full suite + commit**

```bash
.venv/bin/pytest -q
git add src/agentic_os/ui/text_render.py tests/test_text_render.py \
        src/agentic_os/ui/board_render.py tests/test_board_render.py
git commit -m "feat: shared markdown-lite renderer — chat replies stop showing raw **"
```

---

### Task 4: DEFAULT_PERSONA matches the toned-down persona

**Files:**
- Modify: `src/agentic_os/persona.py:3`
- Test: `tests/test_persona.py` (existing — must stay green)

Context: `~/brain/kai/persona.md` was already rewritten (warm-first, wit as seasoning, opinions only where they matter, name-address every other reply). `DEFAULT_PERSONA` is the fallback when that file is missing; it must carry the same tone.

**Interfaces:**
- Consumes / Produces: `DEFAULT_PERSONA: str` (existing name, content-only change).

- [ ] **Step 1: Update the constant**

In `src/agentic_os/persona.py`, replace line 3 with:

```python
DEFAULT_PERSONA = (
    "You are Kai, Suprasidh's companion — warm, brief, dry-witted, loyal. "
    "Helpful first; opinionated only where it counts (deadlines, money, sleep). "
    "Address him by name now and then. Never a yes-man, never a nag."
)
```

- [ ] **Step 2: Verify existing tests still pass**

Run: `.venv/bin/pytest -q tests/test_persona.py`
Expected: PASS (`test` at line 18 asserts `"kai" in DEFAULT_PERSONA.lower()` — still true)

- [ ] **Step 3: Full suite + commit**

```bash
.venv/bin/pytest -q
git add src/agentic_os/persona.py
git commit -m "feat: DEFAULT_PERSONA fallback matches toned-down persona"
```

---

### Task 5: aurora shell + state renderer (`aurora_render.py`)

**Files:**
- Create: `src/agentic_os/ui/aurora_render.py`
- Reference (read-only source to adapt): `.superpowers/brainstorm/25377-1783851094/content/aurora-panel-v5-full.html`
- Test: `tests/test_aurora_render.py` (new)

**Interfaces:**
- Consumes: `BoardModel` (`agentic_os.board`), `render_md_block` from Task 3.
- Produces (Task 6 depends on these exact names):
  - `render_shell() -> str` — the static aurora HTML document. Loaded once per panel lifetime. Contains no data.
  - `render_state(model: BoardModel, line_html: str | None, pending: list[tuple[int, str]]) -> dict` — JSON-able dict with keys `schedule_html`, `tasks_html`, `pending_html` (always strings) and `line_html` (string or `None`; `None` means "leave Kai's line untouched", used by board refreshes that must not clobber a conversation).
  - JS contract inside the shell (Task 6 calls these via `evaluateJavaScript`): `applyState(state)`, `showThinking()`, `pauseShader()`, `resumeShader()`, `focusSay()`. Page → native messages on the existing `board` handler: `{action:"ready"}` once at load, `{action:"say", text}` on Enter, plus the pre-existing `{action:"complete_task", category, index}` and `{action:"confirm_pending", id}`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_aurora_render.py`:

```python
from datetime import date

from agentic_os.ui.aurora_render import render_shell, render_state

# `minimal_model` is a pytest fixture in tests/conftest.py — Step 1a below
# moves the minimal-BoardModel construction there OUT of test_board_render.py
# (which Task 6 deletes), so both files use it without imports.


def test_shell_is_static_and_complete():
    shell = render_shell()
    for needle in (
        'id="gl"', 'id="say"', 'id="line"', 'id="schedule"', 'id="tasks"',
        'id="pending"', "function applyState", "function showThinking",
        "function pauseShader", "function resumeShader", "function focusSay",
        '"ready"', '"say"',
    ):
        assert needle in shell, needle
    # the canned voice demo must not ship
    assert "VOICE" not in shell
    assert "FALLBACK" not in shell
    # no data baked into the shell
    assert "Masters 27" not in shell


def test_state_shape_and_line_passthrough(minimal_model):
    state = render_state(minimal_model, "<div>hi</div>", [])
    assert set(state) == {"schedule_html", "tasks_html", "line_html", "pending_html"}
    assert state["line_html"] == "<div>hi</div>"
    assert render_state(minimal_model, None, [])["line_html"] is None


def test_state_escapes_task_text(minimal_model):
    # minimal_model must contain at least one task whose text includes <script>
    # — extend the fixture inline if needed.
    state = render_state(minimal_model, None, [])
    assert "<script>" not in state["tasks_html"]


def test_pending_renders_confirm_button(minimal_model):
    state = render_state(minimal_model, None, [(7, "move standup to 4pm")])
    assert 'data-id="7"' in state["pending_html"]
    assert "confirmPending" in state["pending_html"]
    assert "move standup to 4pm" in state["pending_html"]
```

- [ ] **Step 1a: Create the shared fixture**

Create `tests/conftest.py` with a `minimal_model` fixture: lift the minimal-`BoardModel` construction that `tests/test_board_render.py`'s existing tests use (read that file and move, don't duplicate), then point that file's tests at the fixture. Include a task whose text contains `<script>alert(1)</script>` so the escaping test above is meaningful — but if that breaks an existing board_render assertion, leave the fixture as-is and have `test_state_escapes_task_text` build its own one-task model inline instead.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest -q tests/test_aurora_render.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.ui.aurora_render'`

- [ ] **Step 3: Implement**

Create `src/agentic_os/ui/aurora_render.py`. The CSS and shader are lifted from the v5 mockup with these deliberate changes: canned `VOICE`/`FALLBACK`/`reply()` deleted; input posts to native; `applyState`/`showThinking`/`pauseShader`/`resumeShader`/`focusSay` added; nudge lines replaced with three calm generic ones; columns get real ids and hold no baked data; `.col` sizing tightened for a 1040px panel; `.box` checkboxes and Confirm buttons are live.

```python
# src/agentic_os/ui/aurora_render.py
"""Aurora panel: static shell + JSON state. The shell loads into the WKWebView
once per panel lifetime; data arrives via applyState() so the WebGL aurora
never restarts. No AppKit/WebKit imports here."""
from __future__ import annotations

import html as html_mod

from ..board import BoardModel

_CSS = """
  * { box-sizing: border-box; margin: 0; }
  html, body { height: 100%; }
  body { font: 14px/1.5 -apple-system, "SF Pro Text", sans-serif;
         background: #000; color: rgba(235,238,245,.92); overflow: hidden; }
  .panel { position: relative; width: 100vw; height: 100vh; background: #010103; overflow: hidden; }
  #gl { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .panel::after {
    content: ""; position: absolute; inset: 0; z-index: 6; pointer-events: none;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)' opacity='0.04'/%3E%3C/svg%3E");
  }
  .cols { position: absolute; inset: 0; z-index: 2; display: flex; justify-content: space-between; padding: 30px 26px; pointer-events: none; }
  .col { width: 24%; min-width: 220px; padding: 16px 18px; overflow: hidden; pointer-events: auto;
         align-self: flex-start; background: rgba(5,5,10,.38);
         border: 1px solid rgba(255,255,255,.055); border-radius: 14px;
         backdrop-filter: blur(18px) saturate(130%);
         opacity: .5; transition: opacity .35s ease; }
  .col:hover { opacity: 1; }
  h2 { font: 600 10.5px/1 "SF Mono", ui-monospace, monospace; text-transform: uppercase;
       letter-spacing: .14em; color: rgba(235,238,245,.42); margin: 17px 0 9px; }
  h2:first-child { margin-top: 0; }
  .entry { padding: 6px 0 6px 12px; margin: 2px 0; border-left: 1px solid rgba(139,124,246,.65); }
  .free { color: rgba(235,238,245,.28); font-size: 12px; padding: 5px 0 5px 13px; }
  .time { font: 500 10.5px/1.6 "SF Mono", ui-monospace, monospace; color: rgba(178,166,255,.75); display: block; }
  .task { display: flex; gap: 10px; align-items: center; padding: 5px 0; }
  .box { width: 13px; height: 13px; flex: none; border-radius: 4px; cursor: pointer;
         border: 1px solid rgba(255,255,255,.2); background: rgba(255,255,255,.02); }
  .box.done { background: rgba(139,124,246,.65); border-color: rgba(139,124,246,.65); }
  .cat { font: 10.5px "SF Mono", ui-monospace, monospace; color: rgba(235,238,245,.35); }
  .ovd h2 { color: rgba(240,168,184,.8); }
  .note { color: rgba(235,238,245,.3); font-size: 12px; font-style: italic; }
  .proj { padding: 4px 0; color: rgba(235,238,245,.75); }
  .proj strong { font-weight: 600; color: rgba(235,238,245,.92); }
  .proj .cat { display: block; }
  .nucleus { position: absolute; z-index: 3; left: 50%; top: 47%;
             transform: translate(-50%, -50%); width: min(560px, 50vw); text-align: center; }
  .kai-name { font: 700 13px/1 -apple-system, sans-serif; letter-spacing: .46em; text-transform: uppercase;
              padding-left: .46em;
              background: linear-gradient(90deg, #c4a5fd, #e879f9, #5eead4);
              -webkit-background-clip: text; background-clip: text; color: transparent; }
  .kai-line { margin-top: 18px;
              font: 480 clamp(19px, 1.9vw, 26px)/1.5 "New York", ui-serif, Georgia, serif;
              color: rgba(248,247,255,.97);
              text-shadow: 0 2px 18px rgba(0,0,0,.85), 0 0 42px rgba(139,92,246,.35);
              min-height: 3.1em; max-height: 9em; overflow-y: auto; }
  .kai-line .thinking { letter-spacing: .3em; color: rgba(196,165,253,.8); }
  .kai-line.swap { animation: swap .45s ease; }
  @keyframes swap { 0% { opacity: 0; transform: translateY(4px);} 100% { opacity: 1; transform: none;} }
  #pending { margin-top: 14px; }
  .pending { display: inline-flex; align-items: center; gap: 12px; margin: 4px 0;
             background: rgba(8,7,15,.62); border: 1px solid rgba(167,139,250,.28);
             border-radius: 11px; padding: 7px 14px; font-size: 13px;
             backdrop-filter: blur(18px) saturate(140%); }
  .pending button { border: 1px solid rgba(167,139,250,.6); background: rgba(139,92,246,.35);
                    color: rgba(240,240,250,.95); border-radius: 7px; padding: 3px 14px;
                    font-size: 12px; cursor: pointer; }
  .pending button:disabled { opacity: .5; cursor: default; }
  .capture { margin: 24px auto 0; max-width: 480px; display: flex; align-items: center; gap: 11px;
             background: rgba(8,7,15,.62); border: 1px solid rgba(167,139,250,.28);
             border-radius: 13px; padding: 3px 16px;
             backdrop-filter: blur(18px) saturate(140%);
             transition: border-color .25s ease, box-shadow .25s ease; }
  .capture:focus-within { border-color: rgba(196,165,253,.75);
                          box-shadow: 0 0 0 1px rgba(196,165,253,.25), 0 0 34px rgba(139,92,246,.28); }
  .capture input { flex: 1; background: none; border: 0; outline: 0; padding: 12px 0;
                   font: 400 14.5px/1.4 -apple-system, "SF Pro Text", sans-serif;
                   color: rgba(240,240,250,.95); caret-color: #c4a5fd; }
  .capture input::placeholder { color: rgba(235,238,245,.38); }
  .dot { width: 8px; height: 8px; border-radius: 50%; flex: none;
         background: linear-gradient(135deg, #a78bfa, #4fd1c5);
         animation: pulse 3.5s ease-in-out infinite; }
  @keyframes pulse { 0%,100% { box-shadow: 0 0 7px rgba(167,139,250,.45);} 50% { box-shadow: 0 0 15px rgba(167,139,250,.9);} }
  @media (prefers-reduced-motion: reduce) { .dot { animation: none; } .kai-line.swap { animation: none; } }
"""

_JS = """
const line = document.getElementById('line');
const say = document.getElementById('say');
const sched = document.getElementById('schedule');
const tasks = document.getElementById('tasks');
const pend = document.getElementById('pending');

function post(msg){ window.webkit.messageHandlers.board.postMessage(msg); }

function swapLine(html){
  line.innerHTML = html;
  line.classList.remove('swap'); void line.offsetWidth; line.classList.add('swap');
}
function applyState(s){
  sched.innerHTML = s.schedule_html;
  tasks.innerHTML = s.tasks_html;
  pend.innerHTML = s.pending_html;
  if (s.line_html !== null) { swapLine(s.line_html); armNudge(); }
}
function showThinking(){
  line.innerHTML = '<span class="thinking">&middot; &middot; &middot;</span>';
}
function focusSay(){ say.focus(); }
function completeTask(el){
  post({action: 'complete_task', category: el.dataset.category,
        index: parseInt(el.dataset.index, 10)});
  el.classList.add('done');
}
function confirmPending(el){
  post({action: 'confirm_pending', id: parseInt(el.dataset.id, 10)});
  el.disabled = true;
}
say.addEventListener('keydown', e => {
  if (e.key === 'Enter' && say.value.trim()) {
    post({action: 'say', text: say.value.trim()});
    say.value = '';
  }
});

/* she initiates: one calm nudge after 40s of silence */
const NUDGES = [
  "Still around? No rush — I'm here when you are.",
  "Quiet night. Say the word if you want the plate.",
  "Take your time. I keep the lights on either way.",
];
let nudgeTimer, ni = 0;
function armNudge(){
  clearTimeout(nudgeTimer);
  nudgeTimer = setTimeout(() => { swapLine(NUDGES[ni++ % NUDGES.length]); }, 40000);
}

/* ---- aurora arc shader (v5, verbatim) ---- */
const canvas = document.getElementById('gl');
const gl = canvas.getContext('webgl', { alpha: false, antialias: false });

const VSRC = `
attribute vec2 p;
void main(){ gl_Position = vec4(p, 0., 1.); }
`;
const FSRC = `
precision mediump float;
uniform vec2 u_res;
uniform float u_t;
float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1.,0.)), f.x),
             mix(hash(i + vec2(0.,1.)), hash(i + vec2(1.,1.)), f.x), f.y);
}
float fbm(vec2 p){
  float v = 0., a = .5;
  for(int i = 0; i < 4; i++){
    v += a * noise(p);
    p = p * 2.03 + vec2(17., 9.);
    a *= .5;
  }
  return v;
}
void main(){
  vec2 uv = gl_FragCoord.xy / u_res;
  float asp = u_res.x / u_res.y;
  vec2 c = vec2((uv.x - .5) * asp, uv.y - .47);
  float t = u_t * .06;
  float breathe = .82 + .18 * sin(u_t * .4);
  float curveY = .30 - .10 * c.x * c.x;
  float d = c.y - curveY;
  float drift = fbm(vec2(c.x * 2.1 + t, t * .5)) * 1.5;
  float rays  = fbm(vec2(c.x * 10.5 + drift, d * 1.1 - t * .8));
  rays = pow(rays, 1.7) * 1.6;
  float above = smoothstep(.10, .0, d);
  float below = smoothstep(-.32, -.05, d);
  float band = above * below;
  float centreW = .2 + .8 * exp(-c.x * c.x * 1.5);
  float curtain = band * rays * breathe * centreW;
  float r = length(c * vec2(.85, 1.4));
  float core = exp(-r * r * 3.2) * .32 * breathe;
  float sweep = clamp(uv.x + .12 * sin(t * 2.), 0., 1.);
  vec3 violet  = vec3(.545, .361, .965);
  vec3 magenta = vec3(.851, .275, .937);
  vec3 teal    = vec3(.196, .861, .779);
  vec3 arcCol = mix(violet, magenta, smoothstep(.0, .55, sweep));
  arcCol = mix(arcCol, teal, smoothstep(.55, 1., sweep));
  vec3 col = vec3(.003, .003, .009);
  col += arcCol * curtain * 2.0;
  col += mix(violet, teal, sweep) * core * .5;
  float d2 = c.y - (curveY + .13);
  float rays2 = fbm(vec2(c.x * 4.2 - drift, d2 * 1.4 + t));
  col += mix(teal, violet, sweep) * smoothstep(.09, .0, abs(d2)) * rays2 * .25 * breathe;
  float vig = smoothstep(1.25, .45, length(vec2(c.x * .72, c.y * 1.1)));
  col *= vig;
  col = max(col - .008, 0.);
  gl_FragColor = vec4(col, 1.);
}
`;
function compile(type, src){
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if(!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(s));
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, compile(gl.VERTEX_SHADER, VSRC));
gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FSRC));
gl.linkProgram(prog); gl.useProgram(prog);
const buf = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, buf);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW);
const loc = gl.getAttribLocation(prog, 'p');
gl.enableVertexAttribArray(loc);
gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
const uRes = gl.getUniformLocation(prog, 'u_res');
const uT = gl.getUniformLocation(prog, 'u_t');
function resize(){
  /* half-res render — GPU-cheap, upscale blur is free softness */
  const w = canvas.clientWidth / 2, h = canvas.clientHeight / 2;
  canvas.width = w; canvas.height = h;
  gl.viewport(0, 0, w, h);
  gl.uniform2f(uRes, w, h);
}
resize();
addEventListener('resize', resize);

const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
let start, raf;
function frame(ts){
  if (start === undefined) start = ts;
  gl.uniform1f(uT, (ts - start) / 1000);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  if (!reduceMotion) raf = requestAnimationFrame(frame);
}
function pauseShader(){
  cancelAnimationFrame(raf); raf = undefined;
  clearTimeout(nudgeTimer);  /* no nudges into an invisible panel */
}
function resumeShader(){
  if (raf === undefined) raf = requestAnimationFrame(frame);
  armNudge();
}
document.addEventListener('visibilitychange', () => {
  document.hidden ? pauseShader() : resumeShader();
});
raf = requestAnimationFrame(frame);
armNudge();
post({action: 'ready'});
"""


def _esc(text: str) -> str:
    return html_mod.escape(str(text))


def _render_schedule(model: BoardModel) -> str:
    if model.calendar_error:
        return '<div class="note">calendar unavailable</div>'
    parts = ["<h2>Today</h2>"]
    for e in model.timeline:
        time_str = f"{e.start:%H:%M}&ndash;{e.end:%H:%M}"
        if e.kind == "event":
            parts.append(
                f'<div class="entry"><span class="time">{time_str} &middot; '
                f"{_esc(e.calendar_name)}</span>{_esc(e.title)}</div>"
            )
        else:
            parts.append(f'<div class="free">{time_str} — free</div>')
    if len(parts) == 1:
        parts.append('<div class="note">no events today</div>')
    return "".join(parts)


def _task_row(cat: str, idx: int, task) -> str:
    return (
        f'<div class="task"><span class="box" data-category="{_esc(cat)}" '
        f'data-index="{idx}" onclick="completeTask(this)"></span>'
        f'<span>{_esc(task.text)} <span class="cat">{_esc(cat)}</span></span></div>'
    )


def _render_tasks(model: BoardModel) -> str:
    parts = ['<div class="ovd"><h2>Overdue</h2>']
    if model.overdue:
        parts.extend(_task_row(c, i, t) for c, i, t in model.overdue)
    else:
        parts.append('<div class="note">nothing overdue</div>')
    parts.append("</div><h2>Due today</h2>")
    if model.due_today:
        parts.extend(_task_row(c, i, t) for c, i, t in model.due_today)
    else:
        parts.append('<div class="note">nothing due</div>')
    parts.append("<h2>Projects</h2>")
    if model.project_actions:
        for name, actions in model.project_actions:
            acts = "".join(f'<span class="cat">{_esc(a)}</span>' for a in actions)
            parts.append(f'<div class="proj"><strong>{_esc(name)}</strong>{acts}</div>')
    else:
        parts.append('<div class="note">no project actions</div>')
    return "".join(parts)


def _render_pending(pending: list[tuple[int, str]]) -> str:
    return "".join(
        f'<div class="pending"><span>{_esc(desc)}</span>'
        f'<button data-id="{pid}" onclick="confirmPending(this)">Confirm</button></div>'
        for pid, desc in pending
    )


def render_state(
    model: BoardModel,
    line_html: str | None,
    pending: list[tuple[int, str]],
) -> dict:
    """JSON-able payload for the shell's applyState(). line_html=None means
    'leave Kai's line untouched' (board refreshes mid-conversation)."""
    return {
        "schedule_html": _render_schedule(model),
        "tasks_html": _render_tasks(model),
        "line_html": line_html,
        "pending_html": _render_pending(pending),
    }


def render_shell() -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{_CSS}</style></head>
<body>
<div class="panel">
  <canvas id="gl"></canvas>
  <div class="cols">
    <div class="col" id="schedule"></div>
    <div class="col" id="tasks"></div>
  </div>
  <div class="nucleus">
    <div class="kai-name">Kai</div>
    <div class="kai-line" id="line"></div>
    <div id="pending"></div>
    <label class="capture"><span class="dot"></span>
      <input id="say" type="text"
             placeholder="talk to me — !date @client #tag saves a task"
             autocomplete="off"></label>
  </div>
</div>
<script>{_JS}</script>
</body></html>"""
```

Note the `<script>` moved to the end of `<body>` (the mockup had it there too) — element lookups run after the DOM exists, no load-event wiring needed.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest -q tests/test_aurora_render.py`
Expected: PASS (all)

- [ ] **Step 5: Full suite + commit**

```bash
.venv/bin/pytest -q
git add src/agentic_os/ui/aurora_render.py tests/test_aurora_render.py tests/conftest.py
git commit -m "feat: aurora shell + state renderer — v5 nucleus UI, data via applyState"
```

---

### Task 6: panel rewire — aurora is the real ⌥Space UI

**Files:**
- Modify: `src/agentic_os/ui/panel.py` (setup, toggle, dispatch, rebuild path, message handler)
- Delete: `src/agentic_os/ui/board_render.py`, `tests/test_board_render.py` (panel is its only consumer; the shared model fixture must live in `tests/conftest.py` after Task 5)
- Test: existing suite (panel logic is PyObjC — covered by Task 7's live smoke, per house pattern)

**Interfaces:**
- Consumes: `render_shell`, `render_state` (Task 5), `route_input` (Task 2), `render_md_block` (Task 3).
- Produces: no new public API. `refreshBoard_(sender)` keeps its exact name/signature (grep for external callers, e.g. `ui/app.py`, before changing anything about it).

- [ ] **Step 1: Check external callers**

Run: `grep -rn "refreshBoard\|_reload_with_overlay\|render_board" src/ --include="*.py" | grep -v panel.py`
Expected: `refreshBoard_` may appear in `ui/app.py` (keep its behavior identical); `render_board` must appear nowhere outside `board_render.py` itself. If anything else surfaces, adapt it to the new push path in this task.

- [ ] **Step 2: Rewrite panel wiring**

In `src/agentic_os/ui/panel.py`, apply all of the following.

Panel dimensions (lines 24-25) — the nucleus + two 220px columns need room:

```python
PANEL_WIDTH = 1040
PANEL_HEIGHT = 640
```

`setup_` — drop the NSTextField entirely (delete lines 39-44 and the `NSTextField` import); the webview fills the content view and loads the shell once:

```python
        controller = WKUserContentController.alloc().init()
        controller.addScriptMessageHandler_name_(self, "board")
        config = WKWebViewConfiguration.alloc().init()
        config.setUserContentController_(controller)
        self.webview = WKWebView.alloc().initWithFrame_configuration_(
            NSMakeRect(0, 0, PANEL_WIDTH, PANEL_HEIGHT), config
        )
        self.panel.contentView().addSubview_(self.webview)

        from .aurora_render import render_shell

        # The shell loads exactly once; every later update is an applyState()
        # push, so the WebGL aurora never restarts mid-conversation.
        self.webview.loadHTMLString_baseURL_(render_shell(), None)
```

`toggle` — pause/resume the shader and focus the in-page input; the hide branch keeps its distill/generation logic verbatim, plus one line:

```python
    def toggle(self) -> None:
        if self.panel.isVisible():
            self.webview.evaluateJavaScript_completionHandler_("pauseShader()", None)
            history = self.chat_history
            self._chat_gen += 1  # invalidate any in-flight _chat_ for this conversation
            self.chat_history = []
            self.pending_actions = []  # confirm must never fire against a stale conversation
            if history:
                threading.Thread(target=self._distill_, args=(history,), daemon=True).start()
            self.panel.orderOut_(None)
            return
        btn_window = self.anchor_button.window()
        btn = btn_window.frame()
        screen = btn_window.screen().visibleFrame()
        size = self.panel.frame().size
        x, y = compute_panel_origin(
            btn.origin.x, btn.origin.y, btn.size.width, btn.size.height,
            screen.origin.x, screen.origin.y, screen.size.width, screen.size.height,
            size.width, size.height,
        )
        self.panel.setFrameOrigin_((x, y))
        self.panel.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.panel.makeFirstResponder_(self.webview)
        self.webview.evaluateJavaScript_completionHandler_(
            "resumeShader(); focusSay();", None
        )
        self.refreshBoard_(None)
```

Delete `controlTextDidEndEditing_` and the `_NSReturnTextMovement` constant (no NSTextField left). `_dispatch` stays, with the chat branch's thinking indicator moving in-page (dispatch always runs on the main thread — WKScriptMessageHandler callbacks arrive there):

```python
    def _dispatch(self, raw: str) -> None:
        from ..routing import route_input

        kind, payload = route_input(raw, len(self.pending_actions))
        if kind == "plate":
            self.refreshBoard_(None)
        elif kind == "confirm":
            self._start_confirm(self.pending_actions[0].id)
        elif kind == "confirm_ambiguous":
            self._say_line("multiple proposals pending — use the Confirm buttons")
        elif kind == "capture":
            threading.Thread(
                target=self._capture_, args=(payload,), daemon=True
            ).start()
        elif kind == "chat":
            self.webview.evaluateJavaScript_completionHandler_("showThinking()", None)
            threading.Thread(
                target=self._chat_, args=(payload,), daemon=True
            ).start()
```

The rebuild path — `_rebuild_and_show`/`setBoardHTML_`/`_reload_with_overlay` are replaced by a state push (same generation guard, same thread discipline):

```python
    def refreshBoard_(self, sender) -> None:
        threading.Thread(
            target=self._rebuild_and_push, args=(None,), daemon=True
        ).start()

    def _say_line(self, message: str) -> None:
        threading.Thread(
            target=self._rebuild_and_push, args=(message,), daemon=True
        ).start()

    def _greeting_line(self) -> str:
        """Kai's opening line: today's real brief if there is one, else a
        quiet default. Deliberately not an LLM call — no per-open latency
        or gateway roulette."""
        try:
            import json as json_mod
            from datetime import date

            from ..config import state_dir

            payload = json_mod.loads((state_dir() / "latest_brief.json").read_text())
            if payload.get("date") == date.today().isoformat() and payload.get("text"):
                return payload["text"]
        except (OSError, ValueError):
            pass
        return "You're here. What are we doing tonight?"

    def _rebuild_and_push(self, line_text: str | None) -> None:
        """Build the board and push it into the live shell as JSON.
        line_text None = leave Kai's line alone — unless the conversation
        hasn't started, in which case she greets."""
        with self._board_gen_lock:
            self._board_gen += 1
            gen = self._board_gen

        import json as json_mod
        from datetime import date

        from ..board import build_board
        from ..brain import BrainStore
        from ..config import brain_root
        from .aurora_render import render_state
        from .text_render import render_md_block

        try:
            events, calendar_error = self._fetch_events()
            store = BrainStore(brain_root())
            model = build_board(
                store, brain_root(), events, date.today(),
                calendar_error=calendar_error,
            )
            if line_text is None and not self.chat_history:
                line_text = self._greeting_line()
            line_html = render_md_block(line_text) if line_text is not None else None
            state = render_state(
                model, line_html,
                [(p.id, p.description) for p in self.pending_actions],
            )
        except Exception as exc:  # board failures surface in her line, not a crash
            state = {
                "schedule_html": "", "tasks_html": "",
                "line_html": render_md_block(f"board error: {exc}"),
                "pending_html": "",
            }
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            self.applyState_, (gen, json_mod.dumps(state)), False
        )

    def applyState_(self, payload) -> None:
        gen, state_json = payload
        if gen != self._board_gen:
            return  # stale push — a newer rebuild was dispatched after this one
        self.webview.evaluateJavaScript_completionHandler_(
            f"applyState({state_json})", None
        )
```

(`json.dumps` default `ensure_ascii=True` makes the payload safe to inline into a JS call — no U+2028/29 hazards.)

Message handler — add `say` and `ready` to the existing actions:

```python
    def userContentController_didReceiveScriptMessage_(self, controller, message):
        body = message.body()
        try:
            action = body["action"]
        except (TypeError, KeyError):
            return
        if action == "say":
            try:
                text = str(body["text"])
            except (TypeError, KeyError):
                return
            self._dispatch(text)
        elif action == "ready":
            self.refreshBoard_(None)
        elif action == "complete_task":
            try:
                category = str(body["category"])
                index = int(body["index"])
            except (TypeError, KeyError, ValueError):
                return
            threading.Thread(
                target=self._complete_task_, args=(category, index), daemon=True
            ).start()
        elif action == "confirm_pending":
            try:
                pid = int(body["id"])
            except (TypeError, KeyError, ValueError):
                return
            self._start_confirm(pid)
```

Finally, retarget the four result-message call sites from `_rebuild_and_show(message)` to `_rebuild_and_push(message)` — in `_capture_` (line 231), `_chat_` (line 288), `_execute_pending` (line 352), and `_complete_task_` (line 363). No other changes inside those methods.

- [ ] **Step 3: Delete the retired renderer**

```bash
git rm src/agentic_os/ui/board_render.py tests/test_board_render.py
```

(The `#kai` brief strip dies with it — the brief now IS the greeting line in the nucleus. If Task 5 left the shared model fixture importing from `tests/test_board_render.py`, move it fully into `tests/conftest.py` now.)

- [ ] **Step 4: Full suite**

Run: `.venv/bin/pytest -q`
Expected: PASS. If anything still imports `board_render`, Step 1 missed a caller — fix it, don't resurrect the file.

- [ ] **Step 5: Import sanity check (PyObjC import-time selector errors)**

Run: `.venv/bin/python -c "import agentic_os.ui.panel; print('ok')"`
Expected: `ok` (a `BadPrototypeError` here means a selector-naming violation — see Global Constraints)

- [ ] **Step 6: Commit**

```bash
git add -A src/agentic_os/ui tests
git commit -m "feat: aurora panel is the real ⌥Space UI — shell loads once, state pushes as JSON"
```

---

### Task 7: live smoke, RAM gate, docs (needs Suprasidh — do not subagent-dispatch)

**Files:**
- Modify: `docs/RAM_GATE.md` (new section), `BUILD_PLAN.md` (status update)

- [ ] **Step 1: Restart agentd on the new code**

```bash
pkill -f "bin/agentd" ; sleep 1
nohup ~/agentic-os/.venv/bin/agentd > /tmp/agentd.log 2>&1 &
sleep 2; pgrep -fl "bin/agentd" && tail -3 /tmp/agentd.log
```

- [ ] **Step 2: Run the live checklist with Suprasidh** (reword any message that gets a stale/empty reply before suspecting code — gateway quirks)

1. ⌥Space → aurora panel: shader breathing, columns show real schedule/tasks, greeting line present (today's brief if one exists).
2. Type `hi who u` (no `?`) → thinking-dots, then a real persona reply, formatted (no raw `**` anywhere).
3. Plain chat with markdown in the reply → bold/bullets render.
4. `rotate creds !2026-07-31` → saves instantly as a task (no thinking-dots, no API call), her line confirms, task appears in the column.
5. Un-markered task phrasing ("add rotate creds to my list") → goes to Kai; she saves via add_task; confirm the task landed.
6. Calendar-touching ask → proposal + Confirm button under her line; button and `yes` both work.
7. Task checkbox in the column → completes the task.
8. Idle 40s with panel open → one calm nudge appears.
9. Close panel (⌥Space) → reopen: fresh conversation, no stale line, shader resumed. Check `distill_status.json` afterward (gateway-eaten is expected until the key swap).
10. Name-address + tone: across several replies she uses his name naturally and the pushiness is gone.

- [ ] **Step 3: RAM gate**

```bash
ps -o rss= -p "$(pgrep -f 'bin/agentd')" | awk '{printf "%.1f MB\n", $1/1024}'
```

Measure idle-after-open and post-chat. Expected: both < 200MB. Record both numbers.

- [ ] **Step 4: Docs + commit**

Add a "Kai panel v2" section to `docs/RAM_GATE.md` (checklist outcomes + RSS numbers + any bugs found/fixed, following the file's existing per-phase format). Update `BUILD_PLAN.md`'s Kai Phase 2 section: chat-default + aurora shipped, v5-r3 verdict closed.

```bash
git add docs/RAM_GATE.md BUILD_PLAN.md
git commit -m "docs: Kai panel v2 smoke results + RAM gate"
```
