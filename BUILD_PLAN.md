# BUILD_PLAN

Always-on macOS menu-bar assistant (single Python daemon `agentd`) backed by `~/brain/` — tasks, "what's on my plate", chat with memory, morning digest. Spec: `docs/superpowers/specs/2026-07-03-agentic-os-design.md` (approved). Phase 1 plan: `docs/superpowers/plans/2026-07-03-phase1-brain-io-cli.md` (executed).

## Build order

1. ✅ Repo + spec + phase-1 plan (committed)
2. ✅ Phase 1: config / task_model / parser / brain / gitops / CLI — 36/36 tests, live against real `~/brain` (smoke commits `agentd:` in brain log)
3. ✅ RAM gate: pyobjc skeleton idles ~42MB → **GO** for Approach A (`docs/RAM_GATE.md`)
4. ✅ Spike v2/v3 click-test: v2's clicks fired but panel never appeared (`NSPanel.hidesOnDeactivate` defaults YES for Accessory-policy apps with no bundle); fixed with `setHidesOnDeactivate_(False)` in v3, confirmed working, RSS ~55-71MB (`docs/RAM_GATE.md`)
5. ✅ Phase 2: menu-bar daemon — NSStatusItem, Carbon RegisterEventHotKey (⌥Space), capture panel wired to BrainStore/parser via shared `capture.submit_capture`; RSS 108.3MB (docs/RAM_GATE.md)
6. ⬜ Phase 3: plate view + EventKit (all Google accounts via Calendar.app)
7. ⬜ Phase 4: chat + provider chain (Anthropic → Gemini → OpenAI-compat; work key dies 2026-07-31)
8. ⬜ Phase 5: digest scheduler + notifications + launchd LaunchAgent

## Hard constraints (discovered/confirmed this session)

- `uv run` everything; Python 3.14.6; zero runtime deps in core, pyobjc only under `--extra ui`.
- Brain git ops: NEVER `git add -A` in ~/brain — path-scoped to `tasks/` (`gitops.maybe_commit`), debounced 900s, `agentd:` prefix.
- Tests never touch real brain: `AGENTIC_BRAIN`/`AGENTIC_STATE` env vars → tmp dirs.
- Panels from an Accessory-policy app are INVISIBLE over maximized/fullscreen apps unless `setLevel_(NSStatusWindowLevel)` + `CanJoinAllSpaces|FullScreenAuxiliary`; anchor from `status.button().window().frame()`, never `panel.center()` (caused the "clicked, nothing happened" bug).
- `sleep()`-based timing stalls across macOS system sleep (lost our 30-min sampler at lunch). Digest scheduler must compare wall-clock dates per tick.
- User quota-constrained: subagents default to haiku; Phase 2+ execution is plan-following — cheaper session models are fine.
- Menu-bar icon is ⊙; spike pid printout goes to stdout.
- **PyObjC selector naming:** any `NSObject` subclass method that takes one or more arguments MUST end in a trailing underscore per argument (Objective-C selector-colon convention), e.g. `def setup_(self, x)` not `def setup(self, x)` — PyObjC raises `BadPrototypeError` at class-definition time (import time) otherwise, not at call time. Caught in Task 4 (`CapturePanel.setup`); fixed in code (commit `4a5cfd1`) and in the plan doc itself (`docs/superpowers/plans/2026-07-03-phase2-menubar-hotkey-panel.md`), but **the plan-doc fix is still uncommitted** — commit it alongside Task 5's docs commit, don't lose it.

## Bug state

No open code bugs — Phase 2 (Tasks 1-5) complete, 51/51 tests passing. One bug found and fixed during Task 5's manual smoke test: `parse_capture` (`src/agentic_os/parser.py`) left a stray `!` in saved task text for bang-prefixed relative dates (`!today`, `!tomorrow`, `!<weekday>`) — only the ISO-date branch (`!YYYY-MM-DD`) was stripping the `!`. Fixed with a regression test (`tests/test_parser.py::test_bang_prefixed_relative_dates_strip_the_bang`); see `docs/RAM_GATE.md` for the full writeup.
