# BUILD_PLAN

Always-on macOS menu-bar assistant (single Python daemon `agentd`) backed by `~/brain/` — tasks, "what's on my plate", chat with memory, morning digest. Spec: `docs/superpowers/specs/2026-07-03-agentic-os-design.md` (approved). Phase 1 plan: `docs/superpowers/plans/2026-07-03-phase1-brain-io-cli.md` (executed).

## Build order

1. ✅ Repo + spec + phase-1 plan (committed)
2. ✅ Phase 1: config / task_model / parser / brain / gitops / CLI — 36/36 tests, live against real `~/brain` (smoke commits `agentd:` in brain log)
3. ✅ RAM gate: pyobjc skeleton idles ~42MB → **GO** for Approach A (`docs/RAM_GATE.md`)
4. ✅ Spike v2/v3 click-test: v2's clicks fired but panel never appeared (`NSPanel.hidesOnDeactivate` defaults YES for Accessory-policy apps with no bundle); fixed with `setHidesOnDeactivate_(False)` in v3, confirmed working, RSS ~55-71MB (`docs/RAM_GATE.md`)
5. ⬜ Phase 2 plan (superpowers:writing-plans): menu-bar daemon — NSStatusItem, Carbon RegisterEventHotKey (⌥Space), capture panel wired to BrainStore/parser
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

## Bug state

No open bugs. Spike v2/v3 click-test complete — see step 4. v1's failure was placement/level (root-caused via screenshot); v2's was `hidesOnDeactivate` (root-caused via debug logging + Apple docs default). Both fixed and don't need re-investigating; Phase 2 must carry `setHidesOnDeactivate_(False)`.
