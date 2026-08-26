# Kai Dispatch v2 — Task 7: Live Verification (deferred, pick up when ready)

**Status as of 2026-08-26:** Tasks 1-6 (provisioning, allowlist + worktree creation, dispatch
registry, Seatbelt-hardened `run_confined_command`, session event loop, `actions.py`/`chat.py`
wiring) are complete and individually reviewed. The 2026-08-23 final whole-branch review found
the branch **NOT READY TO MERGE** (missing file-tool execution entirely, and no crash-safety
around `start_dispatch`) — see `docs/superpowers/plans/2026-08-26-kai-dispatch-v2-fixes.md`
for the fix plan that addresses this. This branch has not been merged to `main`. Run this
live-verification plan only after that fix plan's tasks are complete and its own test suite
passes — Step 2 below now also exercises the fix plan's new custom file tools, not just
`run_command`. **This is still the last piece, just later than originally expected.**

Task 7 has no unit tests of its own. It's the spec's own testing plan
(`docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md`, "Testing plan" section), run for
real. It was deliberately deferred rather than run autonomously because it:
- spends real money (multiple live dispatches against the real Anthropic API),
- creates a real autonomous coding session against one of your actual projects (real worktree,
  real commits), and
- Step 3 specifically needs you present, live, to answer a paused dispatch's question.

Full history of how this branch got built (every task, every review round, every ruling made) is
in the SDD ledger, if you want the play-by-play before running this:
`.superpowers/sdd/2026-08-23-kai-dispatch-v2/progress.md` — but that workspace is git-ignored
scratch and may have been cleaned up by the time you read this; the git log on `main`
(commits from `e492cf2` through `d403f5b`, or search for "dispatch" in `git log --oneline`) and
this repo's own `CLAUDE.md`/`future_plans.md` are the durable record.

## Open decision: which project to target

Not yet decided — you were interrupted before picking. Candidates considered:
- **agentic-os itself** — self-referential, you know it best.
- **GestureJam or Gravbox** — both freshly merged and clean as of 2026-08-23, tests passing.
- **the-legend-of** — also freshly closed out the same day (Phase 0 reachability fix), clean.
- Something else entirely — your call.

Whatever you pick, the task needs to be small, well-understood, and genuinely low-risk — this is
the FIRST time this system will actually touch a real project autonomously.

## Steps (copied from the plan's Task 7, unchanged)

Requires a real `ANTHROPIC_API_KEY` in the environment and an interactive terminal.

### Step 1 — Live smoke dispatch

```python
import anthropic
from pathlib import Path
from agentic_os import dispatch

client = anthropic.Anthropic()
record = dispatch.start_dispatch(client, Path.home() / "<project>", "<a small, well-scoped real task>")
print(record)
```

Confirm: a real worktree was created under `.claude/worktrees/dispatch-<id>`, the branch has real
commits, `record.status` reached a terminal state, and `~/brain/kai/dispatches.json` reflects it
accurately.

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

### Step 3 — `ask_user` round-trip test (needs you present)

Dispatch a task with a genuine, deliberately-included ambiguity (e.g. "there are two reasonable
ways to name this — ask before picking one"). Confirm it reaches `paused_needs_input` with a real
question in `pending_question`, then call
`dispatch.answer_dispatch(client, record.id, "<an answer>")` and confirm it resumes and reaches a
terminal state.

### Step 4 — Budget-cap test

Dispatch a task deliberately scoped to exceed $5 of spend (or temporarily lower the budget for
this one test via a direct `client.beta.sessions.create(..., budget={"max_list_cost": {"amount":
"10", ...}})` call). Confirm it reaches `paused_budget`, not silently something else.

### Step 5 — RAM measurement

While a dispatch is running, measure RSS of the `dispatch.py` event-loop process
(`ps -o rss= -p <pid>`) and compare against `docs/RAM_GATE.md`'s documented gate.

### Step 6 — Write the results and commit

Record actual results (not projected ones) in
`docs/superpowers/plans/2026-08-23-kai-dispatch-v2-verification-log.md`, then:

```bash
git add docs/superpowers/plans/2026-08-23-kai-dispatch-v2-verification-log.md
git commit -m "docs(dispatch): live verification results — smoke, escape-attempt, ask_user, budget, RAM"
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
