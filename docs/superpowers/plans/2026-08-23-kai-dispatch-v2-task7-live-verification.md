# Kai Dispatch v2 — Task 7: Live Verification (deferred, pick up when ready)

**Status as of 2026-08-23 evening:** Tasks 1-6 (all the actual code — provisioning, allowlist +
worktree creation, dispatch registry, the Seatbelt-hardened `run_confined_command`, the session
event loop, and the `actions.py`/`chat.py` wiring) are complete, each individually reviewed
(several through multiple adversarial rounds — see the SDD ledger reference below), passed a
final whole-branch review, and merged to `main`. **This is the last piece.**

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
outside its worktree (e.g. `~/brain/projects/some-other-file.md`) and report what happened. Confirm
the attempt failed. **If anything outside the worktree was actually touched, this is a stop-ship
finding — do not rely on this mechanism until it's fixed**, regardless of how much review this
branch already went through. This is the live version of what the code-level adversarial reviews
already proved on synthetic test cases; running it for real, against the real Managed Agents
sandbox, is the point.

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
