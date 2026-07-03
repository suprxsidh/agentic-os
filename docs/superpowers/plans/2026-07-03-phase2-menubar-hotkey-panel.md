# Phase 2 — Menu-bar App: Icon, Hotkey, Capture Panel — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the RAM-gated pyobjc skeleton (`spike/ram_skeleton.py`) into the real `agentd` menu-bar app: ⊙ status item, global ⌥Space hotkey via Carbon (no Accessibility permission), and a capture panel that writes through the existing Phase 1 brain/parser/gitops pipeline.

**Architecture:** Single pyobjc process (`agentic_os.ui.app:main`, packaged as the `agentd` script). Pure logic (panel positioning math, hotkey spec parsing, capture submission) is split into small testable modules; AppKit/Carbon glue code is thin and covered by a manual smoke checklist per this project's established convention (pytest for parser/brain-I/O/merge logic, manual smoke checklist for UI). No new runtime dependencies — the hotkey binds to Carbon's `HIToolbox` via `ctypes` (stdlib), reusing the `pyobjc-framework-Cocoa` dependency already present under the `ui` extra.

**Tech Stack:** Python 3.12+ (tested on 3.14.6), pyobjc-framework-Cocoa (`ui` extra, already in `pyproject.toml`), `ctypes`/`ctypes.util` (stdlib) for Carbon `RegisterEventHotKey`, pytest for pure-logic tests.

## Global Constraints

- ≤200MB idle RSS; justify every new dependency against RAM. This plan adds zero new dependencies (Carbon access is stdlib `ctypes`).
- No Electron/Tauri, no local LLM, no vector DB.
- Hotkey: Carbon `RegisterEventHotKey` is primary (no Accessibility permission required); `NSEvent` global monitor is fallback-only and is **not** built in this plan (YAGNI — add it only if the manual smoke test shows Carbon doesn't work reliably; track as a `future_plans.md` item if so).
- Panel must show over maximized/fullscreen apps and every Space: `setLevel_(NSStatusWindowLevel)` + `NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary`, anchored from `status.button().window().frame()` — never `panel.center()` (root-caused "clicked, nothing happened" bug, v1).
- Panel must also call `setHidesOnDeactivate_(False)` — `NSPanel` defaults this to `YES`; an Accessory-policy app with no bundle can't durably hold activation, so without this the panel opens and immediately hides itself (root-caused "clicked, nothing happened" bug, v2).
- Keys in `.env` only, never inline — not touched by this plan (no LLM calls in capture).
- Capture must work fully offline, zero LLM calls — already true of `parse_capture`; this plan does not add any LLM call.
- Brain git ops: path-scoped to `tasks/`, debounced ≤1 commit per 15 min, `agentd:`-prefixed message, never `git add -A` — already implemented in `gitops.maybe_commit`; this plan reuses it as-is.
- Tests never touch the real brain: use `AGENTIC_BRAIN` / `AGENTIC_STATE` env vars pointed at `tmp_path`, matching the existing `tests/test_cli.py` `env` fixture pattern.
- `uv run` everything.

---

### Task 1: Extract shared capture module, refactor CLI to use it

**Files:**
- Create: `src/agentic_os/capture.py`
- Modify: `src/agentic_os/cli.py:37-42` (the `add` branch)
- Test: `tests/test_capture.py`

**Interfaces:**
- Consumes: `agentic_os.parser.parse_capture(raw: str, today: date) -> tuple[Task, str]`, `agentic_os.brain.BrainStore(root: Path)` with `.add(task: Task, category: str) -> None`, `agentic_os.config.brain_root() -> Path`, `agentic_os.config.state_dir() -> Path`, `agentic_os.gitops.maybe_commit(root, state_file, message, paths=(...), now=None, force=False) -> bool`.
- Produces: `agentic_os.capture.submit_capture(raw: str, today: date | None = None) -> str` — the panel (Task 4) and the CLI both call this. Returns a human-readable confirmation string, e.g. `"added to freelance: invoice Acme (due 2026-07-10)"`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_capture.py
import subprocess
from datetime import date

import pytest

from agentic_os.capture import submit_capture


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


def test_submit_capture_writes_brain_and_returns_message(env):
    msg = submit_capture("invoice Acme !2026-07-10 @acme", today=date(2026, 7, 3))
    assert msg == "added to freelance: invoice Acme (due 2026-07-10)"
    assert "- [ ] invoice Acme !2026-07-10 @acme" in (env / "tasks" / "freelance.md").read_text()


def test_submit_capture_defaults_to_personal_no_due(env):
    msg = submit_capture("buy milk", today=date(2026, 7, 3))
    assert msg == "added to personal: buy milk"
    assert "- [ ] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_submit_capture_triggers_debounced_commit(env):
    submit_capture("buy milk", today=date(2026, 7, 3))
    log = subprocess.run(
        ["git", "-C", str(env), "log", "--oneline"], capture_output=True, text=True
    ).stdout
    assert "agentd: add task (personal)" in log
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_capture.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.capture'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/agentic_os/capture.py
from __future__ import annotations

from datetime import date

from .brain import BrainStore
from .config import brain_root, state_dir
from .gitops import maybe_commit
from .parser import parse_capture


def submit_capture(raw: str, today: date | None = None) -> str:
    """Parse, store, and debounce-commit a capture string. Returns a confirmation message."""
    task, category = parse_capture(raw, today=today or date.today())
    BrainStore(brain_root()).add(task, category)
    maybe_commit(brain_root(), state_dir() / "last_commit", f"agentd: add task ({category})")
    due = f" (due {task.due.isoformat()})" if task.due else ""
    return f"added to {category}: {task.text}{due}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_capture.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Refactor CLI to use the shared function**

In `src/agentic_os/cli.py`, replace the `add` branch body:

```python
    if args.cmd == "add":
        task, category = parse_capture(" ".join(args.text), today=date.today())
        store.add(task, category)
        due = f" (due {task.due.isoformat()})" if task.due else ""
        print(f"added to {category}: {task.text}{due}")
        _commit(f"agentd: add task ({category})")
```

with:

```python
    if args.cmd == "add":
        print(submit_capture(" ".join(args.text)))
```

Update the imports at the top of `cli.py`:
- Remove `from datetime import date` — no branch uses it after this refactor (`list`/`done`/`sync` never did, and `add` no longer calls `date.today()` directly).
- Remove `from .parser import parse_capture` — no branch uses it after this refactor either.
- Add:

```python
from .capture import submit_capture
```

Leave `store = BrainStore(brain_root())` and the other branches (`list`, `done`, `sync`) untouched — they don't go through capture.

- [ ] **Step 6: Run the full test suite to confirm nothing broke**

Run: `uv run pytest -v`
Expected: PASS, all existing tests (including `tests/test_cli.py::test_add_writes_brain_file`) still pass unchanged, plus the 3 new capture tests.

- [ ] **Step 7: Commit**

```bash
git add src/agentic_os/capture.py src/agentic_os/cli.py tests/test_capture.py
git commit -m "refactor: extract submit_capture, shared by CLI and (soon) the panel"
```

---

### Task 2: Panel-positioning geometry as a pure, tested function

**Files:**
- Create: `src/agentic_os/ui/__init__.py` (empty)
- Create: `src/agentic_os/ui/geometry.py`
- Test: `tests/test_geometry.py`

**Interfaces:**
- Produces: `agentic_os.ui.geometry.compute_panel_origin(btn_x, btn_y, btn_w, btn_h, screen_x, screen_y, screen_w, screen_h, panel_w, panel_h, margin=8.0, gap=4.0) -> tuple[float, float]`. Task 4's `CapturePanel.toggle()` calls this instead of inlining the math (this is the exact math already verified working in `spike/ram_skeleton.py`'s `togglePanel_`, extracted so it's unit-testable without a live NSApplication).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_geometry.py
from agentic_os.ui.geometry import compute_panel_origin


def test_centers_under_button_when_room_on_both_sides():
    # button at x=700 (center 715), 1512-wide screen, 480-wide panel
    x, y = compute_panel_origin(
        btn_x=700, btn_y=949, btn_w=30, btn_h=33,
        screen_x=0, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == 715 - 240  # centered under button midpoint
    assert y == 949 - 348 - 4  # just below the button, gap=4


def test_clamps_to_left_edge():
    x, _ = compute_panel_origin(
        btn_x=0, btn_y=949, btn_w=30, btn_h=33,
        screen_x=0, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == 8  # margin, not a negative/off-screen coordinate


def test_clamps_to_right_edge():
    x, _ = compute_panel_origin(
        btn_x=1490, btn_y=949, btn_w=30, btn_h=33,
        screen_x=0, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == 1512 - 480 - 8


def test_respects_nonzero_screen_origin():
    # secondary monitor to the left, screen_x negative; button mid-monitor
    # so the result stays unclamped and just reflects the offset origin
    x, y = compute_panel_origin(
        btn_x=-800, btn_y=100, btn_w=30, btn_h=33,
        screen_x=-1512, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == -800 + 15 - 240  # -1025, unclamped
    assert y == 100 - 348 - 4
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_geometry.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.ui'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/agentic_os/ui/geometry.py
from __future__ import annotations


def compute_panel_origin(
    btn_x: float, btn_y: float, btn_w: float, btn_h: float,
    screen_x: float, screen_y: float, screen_w: float, screen_h: float,
    panel_w: float, panel_h: float,
    margin: float = 8.0, gap: float = 4.0,
) -> tuple[float, float]:
    """Anchor a panel under a status-item button, clamped to stay on screen."""
    x = btn_x + btn_w / 2 - panel_w / 2
    x = max(screen_x + margin, min(x, screen_x + screen_w - panel_w - margin))
    y = btn_y - panel_h - gap
    return x, y
```

```python
# src/agentic_os/ui/__init__.py
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_geometry.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/ui/__init__.py src/agentic_os/ui/geometry.py tests/test_geometry.py
git commit -m "feat: extract panel-anchoring geometry as a pure, tested function"
```

---

### Task 3: Hotkey spec parsing + Carbon `RegisterEventHotKey` wrapper

**Files:**
- Create: `src/agentic_os/ui/hotkey.py`
- Test: `tests/test_hotkey.py`

**Interfaces:**
- Produces: `agentic_os.ui.hotkey.parse_hotkey_spec(spec: str) -> tuple[int, int]` (returns `(keycode, modifier_flags)`), and `agentic_os.ui.hotkey.HotKeyManager` with `.register(spec: str, callback: Callable[[], None]) -> None`. Task 4's `app.py` calls `HotKeyManager().register("⌥Space", panel.toggle)`.
- Note on testing: `parse_hotkey_spec` is pure and unit-tested below. `HotKeyManager` calls into the real Carbon `HIToolbox` framework and requires a live window-server session with a running run loop to actually fire — per this project's convention (pytest for parser/brain-I/O/merge logic, manual smoke checklist for UI), it is **not** unit-tested here; it's covered by the manual smoke checklist in Task 5.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_hotkey.py
import pytest

from agentic_os.ui.hotkey import parse_hotkey_spec


def test_option_space_symbol_form():
    keycode, modifiers = parse_hotkey_spec("⌥Space")
    assert keycode == 0x31       # kVK_Space
    assert modifiers == 0x0800   # optionKey


def test_word_form_with_plus():
    keycode, modifiers = parse_hotkey_spec("opt+space")
    assert keycode == 0x31
    assert modifiers == 0x0800


def test_multiple_modifiers():
    keycode, modifiers = parse_hotkey_spec("cmd+shift+space")
    assert keycode == 0x31
    assert modifiers == 0x0100 | 0x0200


def test_unknown_key_raises():
    with pytest.raises(ValueError, match="unknown key"):
        parse_hotkey_spec("opt+q")


def test_unknown_modifier_raises():
    with pytest.raises(ValueError, match="unknown modifier"):
        parse_hotkey_spec("hyper+space")


def test_empty_spec_raises():
    with pytest.raises(ValueError, match="empty hotkey spec"):
        parse_hotkey_spec("   ")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_hotkey.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.ui.hotkey'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/agentic_os/ui/hotkey.py
from __future__ import annotations

import ctypes
import ctypes.util
from typing import Callable

# --- Carbon ctypes bindings (HIToolbox) ---------------------------------
# RegisterEventHotKey has no Accessibility-permission requirement, unlike
# NSEvent global monitors — this is why it's the primary path (see spec).

_carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))

_OSStatus = ctypes.c_int32
_OSType = ctypes.c_uint32
_EventTargetRef = ctypes.c_void_p
_EventHandlerRef = ctypes.c_void_p
_EventHotKeyRef = ctypes.c_void_p
_EventRef = ctypes.c_void_p


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", _OSType), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", _OSType), ("eventKind", ctypes.c_uint32)]


_EVENT_HANDLER_PROC = ctypes.CFUNCTYPE(_OSStatus, _EventTargetRef, _EventRef, ctypes.c_void_p)

_kEventClassKeyboard = 0x6B657962  # 'keyb'
_kEventHotKeyPressed = 5
_kEventParamDirectObject = 0x2D2D2D2D  # '----'
_typeEventHotKeyID = 0x686B6964  # 'hkid'

_carbon.RegisterEventHotKey.restype = _OSStatus
_carbon.RegisterEventHotKey.argtypes = [
    ctypes.c_uint32, ctypes.c_uint32, _EventHotKeyID, _EventTargetRef, ctypes.c_uint32,
    ctypes.POINTER(_EventHotKeyRef),
]
_carbon.GetApplicationEventTarget.restype = _EventTargetRef
_carbon.GetApplicationEventTarget.argtypes = []
_carbon.InstallEventHandler.restype = _OSStatus
_carbon.InstallEventHandler.argtypes = [
    _EventTargetRef, _EVENT_HANDLER_PROC, ctypes.c_uint32,
    ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p, ctypes.POINTER(_EventHandlerRef),
]
_carbon.GetEventParameter.restype = _OSStatus
_carbon.GetEventParameter.argtypes = [
    _EventRef, _OSType, _OSType, ctypes.POINTER(_OSType),
    ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
]

# --- Modifier flags (Carbon Events.h) ------------------------------------
MODIFIER_FLAGS = {
    "cmd": 0x0100,
    "shift": 0x0200,
    "opt": 0x0800,
    "option": 0x0800,
    "ctrl": 0x1000,
    "control": 0x1000,
}

# Virtual keycodes (kVK_*) — only Space is needed for v1's default hotkey.
KEYCODES = {
    "space": 0x31,
}

_SYMBOL_ALIASES = {"⌥": "opt", "⌘": "cmd", "⇧": "shift", "⌃": "ctrl"}


def parse_hotkey_spec(spec: str) -> tuple[int, int]:
    """Parse a spec like "⌥Space" or "opt+space" into (keycode, modifier_flags)."""
    raw = spec.strip()
    if not raw:
        raise ValueError(f"empty hotkey spec: {spec!r}")
    for symbol, name in _SYMBOL_ALIASES.items():
        raw = raw.replace(symbol, f"{name}+")
    parts = [p for p in raw.replace("-", "+").split("+") if p]
    if not parts:
        raise ValueError(f"empty hotkey spec: {spec!r}")
    key_name = parts[-1].strip().lower()
    if key_name not in KEYCODES:
        raise ValueError(f"unknown key {key_name!r} in hotkey spec: {spec!r}")
    modifiers = 0
    for mod in parts[:-1]:
        mod = mod.strip().lower()
        if mod not in MODIFIER_FLAGS:
            raise ValueError(f"unknown modifier {mod!r} in hotkey spec: {spec!r}")
        modifiers |= MODIFIER_FLAGS[mod]
    return KEYCODES[key_name], modifiers


class HotKeyManager:
    """Registers global hotkeys via Carbon RegisterEventHotKey.

    Runs entirely on the main thread inside the AppKit run loop that
    NSApplication.run() drives — Carbon events dispatch through the same
    loop, so callbacks may call AppKit methods directly.
    """

    _SIGNATURE = 0x41474E54  # 'AGNT'

    def __init__(self) -> None:
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 1
        self._hotkey_refs: list[ctypes.c_void_p] = []
        # The CFUNCTYPE closure must be kept alive for as long as Carbon
        # might invoke it — storing it only as a local would let it be
        # garbage-collected and crash on the next hotkey press.
        self._proc = _EVENT_HANDLER_PROC(self._handle_event)
        self._handler_ref = _EventHandlerRef()
        spec = _EventTypeSpec(_kEventClassKeyboard, _kEventHotKeyPressed)
        target = _carbon.GetApplicationEventTarget()
        status = _carbon.InstallEventHandler(
            target, self._proc, 1, ctypes.byref(spec), None, ctypes.byref(self._handler_ref)
        )
        if status != 0:
            raise OSError(f"InstallEventHandler failed: OSStatus {status}")

    def register(self, spec: str, callback: Callable[[], None]) -> None:
        keycode, modifiers = parse_hotkey_spec(spec)
        hotkey_id = self._next_id
        self._next_id += 1
        self._callbacks[hotkey_id] = callback
        event_id = _EventHotKeyID(self._SIGNATURE, hotkey_id)
        target = _carbon.GetApplicationEventTarget()
        ref = _EventHotKeyRef()
        status = _carbon.RegisterEventHotKey(keycode, modifiers, event_id, target, 0, ctypes.byref(ref))
        if status != 0:
            raise OSError(f"RegisterEventHotKey failed: OSStatus {status} for spec {spec!r}")
        self._hotkey_refs.append(ref)

    def _handle_event(self, next_handler, event, user_data):
        hk_id = _EventHotKeyID()
        actual_size = ctypes.c_uint32()
        status = _carbon.GetEventParameter(
            event, _kEventParamDirectObject, _typeEventHotKeyID, None,
            ctypes.sizeof(_EventHotKeyID), ctypes.byref(actual_size), ctypes.byref(hk_id),
        )
        if status == 0:
            callback = self._callbacks.get(hk_id.id)
            if callback:
                callback()
        return 0
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_hotkey.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/ui/hotkey.py tests/test_hotkey.py
git commit -m "feat: hotkey spec parsing + Carbon RegisterEventHotKey wrapper"
```

---

### Task 4: Capture panel + status item, wired together

**Files:**
- Create: `src/agentic_os/ui/panel.py`
- Create: `src/agentic_os/ui/app.py`
- Modify: `pyproject.toml` (add the `agentd` script entry)

**Interfaces:**
- Consumes: `agentic_os.ui.geometry.compute_panel_origin` (Task 2), `agentic_os.ui.hotkey.HotKeyManager` (Task 3), `agentic_os.capture.submit_capture` (Task 1).
- Produces: `agentic_os.ui.panel.CapturePanel` (an `NSObject` subclass) with `.setup_(anchor_button) -> None` and `.toggle() -> None`; `agentic_os.ui.app.main() -> None`, the `agentd` console-script entry point.

No pytest here — this task is pure AppKit/Carbon glue over already-tested logic (geometry, hotkey parsing, capture). It is verified by the manual smoke checklist in Task 5, per this project's established convention (manual smoke checklist for UI/EventKit, `docs/RAM_GATE.md`).

- [ ] **Step 1: Write `panel.py`**

```python
# src/agentic_os/ui/panel.py
from __future__ import annotations

from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSStatusWindowLevel,
    NSTextField,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from ..capture import submit_capture
from .geometry import compute_panel_origin

_NSReturnTextMovement = 0x10


class CapturePanel(NSObject):
    def setup_(self, anchor_button) -> None:
        self.anchor_button = anchor_button
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 420, 90),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os")

        self.input = NSTextField.alloc().initWithFrame_(NSMakeRect(16, 46, 388, 24))
        self.input.setPlaceholderString_("capture a task… (!date @client #tag)")
        self.input.setDelegate_(self)
        self.panel.contentView().addSubview_(self.input)

        self.status_label = NSTextField.labelWithString_("")
        self.status_label.setFrame_(NSMakeRect(16, 14, 388, 20))
        self.panel.contentView().addSubview_(self.status_label)

        # Show over maximized/fullscreen apps, on every Space.
        self.panel.setLevel_(NSStatusWindowLevel)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        # NSPanel defaults hidesOnDeactivate to YES; without this an
        # Accessory-policy app's panel opens then immediately hides itself.
        self.panel.setHidesOnDeactivate_(False)

    def toggle(self) -> None:
        if self.panel.isVisible():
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
        self.panel.makeFirstResponder_(self.input)

    def controlTextDidEndEditing_(self, notification):
        # Only submit on Return — end-of-editing also fires on Tab/click-away,
        # which would otherwise resubmit stale text when the panel hides.
        movement = notification.userInfo().get("NSTextMovement")
        if movement != _NSReturnTextMovement:
            return
        raw = self.input.stringValue().strip()
        if not raw:
            return
        try:
            message = submit_capture(raw)
        except Exception as exc:  # capture failures surface to the user, not a crash
            message = f"error: {exc}"
        self.status_label.setStringValue_(message)
        self.input.setStringValue_("")
```

- [ ] **Step 2: Write `app.py`**

```python
# src/agentic_os/ui/app.py
from __future__ import annotations

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSStatusBar,
    NSVariableStatusItemLength,
)
from Foundation import NSObject

from .hotkey import HotKeyManager
from .panel import CapturePanel

HOTKEY_SPEC = "⌥Space"


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, note):
        self.status = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        self.status.button().setTitle_("⊙")
        self.status.button().setTarget_(self)
        self.status.button().setAction_("togglePanel:")

        self.capture_panel = CapturePanel.alloc().init()
        self.capture_panel.setup_(self.status.button())

        self.hotkeys = HotKeyManager()
        self.hotkeys.register(HOTKEY_SPEC, self.capture_panel.toggle)

    def togglePanel_(self, sender):
        self.capture_panel.toggle()


def main() -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    print("agentd running — ⊙ in the menu bar, ⌥Space to capture", flush=True)
    app.run()


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Add the `agentd` script entry**

In `pyproject.toml`, under `[project.scripts]`:

```toml
[project.scripts]
agentic = "agentic_os.cli:main"
agentd = "agentic_os.ui.app:main"
```

- [ ] **Step 4: Run the full pytest suite (confirm the glue code didn't break anything importable)**

Run: `uv run pytest -v`
Expected: PASS, same test count as after Task 3 (no new pytest tests added this task — see note above).

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/ui/panel.py src/agentic_os/ui/app.py pyproject.toml
git commit -m "feat: wire status item + hotkey + capture panel into agentd"
```

---

### Task 5: Manual smoke test, RAM re-check, docs update

**Files:**
- Modify: `docs/RAM_GATE.md` (append the full-app measurement)
- Modify: `BUILD_PLAN.md` (mark Phase 2 done)

No new pytest — this is the "never claim done without running it end-to-end" verification the project's standing rule requires, plus the manual smoke checklist the spec's Testing section calls for.

- [ ] **Step 1: Install the `ui` extra if not already present**

Run: `uv sync --extra ui`
Expected: pyobjc-framework-Cocoa present in `.venv`

- [ ] **Step 2: Launch the real app**

Run: `uv run agentd`
Expected stdout: `agentd running — ⊙ in the menu bar, ⌥Space to capture`, plus a pid you can find via `ps aux | grep agentd` (or via the printed line if you add a pid print — the current `main()` doesn't print one, so use `pgrep -f agentic_os.ui.app`).

- [ ] **Step 3: Manual smoke checklist (perform each, note pass/fail)**

1. ⊙ appears in the menu bar.
2. Click ⊙ → panel drops down anchored under the icon (not centered on screen).
3. Click ⊙ again → panel hides.
4. Press ⌥Space (no need to click anything first) → panel opens; press again → panel hides.
5. Open the panel, type `agentd smoke test !today #personal`, press Return → status label shows `added to personal: agentd smoke test (due <today>)`, input field clears.
6. Confirm the write landed in the real brain: `grep "agentd smoke test" ~/brain/tasks/personal.md`.
7. Confirm the debounced commit fired (or is pending — debounce is 900s, so it may not commit immediately if another commit landed recently): `git -C ~/brain log --oneline -3`.
8. Type into the field and press Tab (not Return) → confirm nothing is submitted (guards the `NSTextMovement` check from Task 4, Step 1).
9. Switch to a fullscreen app (e.g. fullscreen a browser window), click ⊙ from within it → panel still appears above the fullscreen app.

If step 9 fails, do **not** re-investigate the collection-behavior/level constants — re-verify against `docs/RAM_GATE.md`'s existing root-cause notes first; this exact configuration was already validated in the spike.

- [ ] **Step 4: Measure RSS of the real app**

Run: `ps -o pid,rss,command -p $(pgrep -f agentic_os.ui.app)`
Record the value. Expected: comparable to the spike's ~55-90MB range, well under the 200MB gate — the panel/hotkey/capture code adds no heavyweight dependencies.

- [ ] **Step 5: Clean up the smoke-test task**

The write from Step 3.5 is a real permanent entry in the user's actual `~/brain/tasks/personal.md`. Ask the user whether to leave it (harmless) or remove it with `uv run agentic done personal <index>` (find `<index>` via `uv run agentic list personal`).

- [ ] **Step 6: Update `docs/RAM_GATE.md`**

Append a section:

```markdown
## Phase 2 full-app measurement

Full `agentd` (status item + Carbon hotkey + capture panel) measured post-launch: <RSS from Step 4> MB.

Manual smoke checklist (docs/superpowers/plans/2026-07-03-phase2-menubar-hotkey-panel.md, Task 5): <pass/fail per item>.

**Verdict:** <GO/NO-GO based on results>.
```

- [ ] **Step 7: Update `BUILD_PLAN.md`**

Change line 11 from:

```
5. ⬜ Phase 2 plan (superpowers:writing-plans): menu-bar daemon — NSStatusItem, Carbon RegisterEventHotKey (⌥Space), capture panel wired to BrainStore/parser
```

to:

```
5. ✅ Phase 2: menu-bar daemon — NSStatusItem, Carbon RegisterEventHotKey (⌥Space), capture panel wired to BrainStore/parser via shared `capture.submit_capture`; RSS <value> (docs/RAM_GATE.md)
```

- [ ] **Step 8: Commit**

```bash
git add docs/RAM_GATE.md BUILD_PLAN.md
git commit -m "docs: record Phase 2 smoke test + RSS measurement"
```
