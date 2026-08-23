# Kai Dispatch v2 — Design Spec

**Status:** Approved by user, 2026-08-23. Ready for implementation planning.

## Goal

Give Kai the ability to autonomously spawn and supervise a real coding session against
one of the user's own projects — proposing the work, running it unattended, and reporting
back — without the user having to manually open a terminal and orchestrate an agent
themselves every time something needs fixing.

## Background

This replaces the vague "Phase 3 dispatcher" sketch that had been sitting in brain notes
since mid-July (iTerm-spawned CLI sessions, a hand-rolled JSONL-polling watcher) and the
"Dispatch v2" line item from the 2026-08-20 practicality/delight design pass, which
explicitly deferred this to its own brainstorming session. This spec is that session's
output.

During research, the original sketch's backend assumption (shell out to the `claude` CLI
in headless/print mode) was replaced with Anthropic's Managed Agents API in **self-hosted
sandbox** mode, which solves the sketch's two hardest problems — "how do I know if it's
stuck, working, or done" and "how do I stop it from touching things it shouldn't" — with
documented platform primitives instead of a bespoke log-scraper. See Architecture below.

## Decisions (user-approved, 2026-08-23)

| Question | Decision |
|---|---|
| Who starts a dispatch? | Kai can propose one (on request or, later, on her own noticing); the user always approves before it starts. Kai never starts one unasked. |
| Backend | Anthropic Managed Agents API, self-hosted sandbox (`EnvironmentWorker` running locally against a real worktree) — not the `claude` CLI directly, not opencode/ox-alpha. |
| Directory scope | All personal project roots (`~/opencode-projects`, `~/claudecode-projects`, `~/coding-projects`, `~/agentic-os` itself). Work/EEN directories are permanently denied, unconditionally, regardless of any other setting. |
| Merge model | Dispatched work always stays on its own branch/worktree. Nothing is ever auto-merged — merging is always a separate, explicit, later step. |
| Blocking-question handling | The agent can pause itself mid-session via a custom `ask_user` tool when it hits a genuine decision. Kai notifies immediately (push-style). If unanswered, the dispatch pauses and the pending question persists as visible state in Kai's panel until answered — never a one-shot notification that can be missed, and never an auto-guessed answer. |
| Concurrency | One dispatch at a time. |

## Architecture

```
User / Kai's noticing logic
        │  propose_dispatch(project, task)
        ▼
  actions.py: propose_dispatch (confirm-gated, same trust tier as run_terminal_command)
        │  user approves
        ▼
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
        ├─ session.status_idle, stop_reason=end_turn → mark dispatch "done", notify
        ├─ session.status_idle, stop_reason=retries_exhausted → mark "failed", notify
        └─ session.status_idle, stop_reason=budget_reached → mark "paused_budget", notify
        │
        ▼
  dispatches.json registry (~/brain/kai/dispatches.json) updated on every state change
```

## Components

- **`src/agentic_os/dispatch.py`** (new) — `propose_dispatch()`, `start_dispatch()`, the
  background event-loop thread, and state-transition logic writing to the registry.
- **`~/brain/kai/dispatches.json`** (new registry file) — one entry per dispatch: id,
  project, task description, session id, branch/worktree path, status, timestamps, and
  the current pending question (if any).
- **One-time setup**: a Managed Agent config (model, system prompt, bash + file-edit
  tools scoped to the worktree, the custom `ask_user` tool) created once via a guarded
  setup path, ID persisted — never recreated per dispatch, per the API's own versioning
  model.
- **`actions.py` additions**: `propose_dispatch` (confirm-gated), `answer_dispatch`
  (routes the user's answer back as `user.custom_tool_result`), and a status verb so the
  user can ask "what's happening with the dispatch on X."
- **The local `EnvironmentWorker` subprocess** — spawned by `dispatch.py`, torn down when
  the dispatch reaches a terminal or budget-paused state.

## Security model — two distinct mechanisms, not one

This is the part of the design that changed most from the original sketch, and it's
worth being explicit about why: a single "ask before every action" policy would defeat
the point of unattended overnight work, so the design splits enforcement into two
different layers with different trust models:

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
2. **Judgment-gated pause (human-in-the-loop, by the agent's own choice).** A custom
   `ask_user` tool the agent invokes deliberately when it hits a genuine product/design
   decision it shouldn't guess at. This drives the notify → pause → persist behavior
   the user approved, and it's the same instinct this session's own dispatched subagents
   already showed by reporting open questions rather than guessing — just made a live,
   resumable mid-session pause instead of something that only surfaces in a final report.

Work/EEN directories are never in the allowlist under any circumstance — this is checked
before a worktree is even created, independent of the structural sandbox boundary above
(defense in depth: both the allowlist check and the sandbox scoping must independently
prevent the wrong directory).

## Budget cap

Every session gets a hard dollar `budget` at creation — a safety net against a runaway
loop that has nothing to do with the `ask_user` mechanism. If hit, the session pauses
(`budget_reached`) and is treated as needing the user's attention (raise the budget to
resume, or treat as done and review what exists so far). Default cap: **$5 per dispatch**
— comparable in scope to the well-scoped single-task ox-alpha/subagent dispatches this
session ran by hand, generous enough for a normal bug-fix-sized task, cheap enough that a
runaway loop is caught before it gets expensive. Adjustable per-dispatch later if a
task's real scope clearly warrants more (e.g. a multi-file feature), but $5 is the
default when not otherwise specified.

## What this explicitly does NOT do (out of scope for this spec)

- Kai does not decide to start a dispatch without the user's explicit approval, even
  though she can *propose* one. Full autonomy over starting work is not what was approved.
- No auto-merge, ever. A dispatch finishing successfully means its branch is ready for
  review — nothing more.
- No concurrent dispatches. One at a time.
- Kai's own "noticing" logic (what makes her decide to propose a dispatch in the first
  place) is not designed here — this spec covers the dispatch mechanism itself. A manual
  chat-triggered `propose_dispatch` call is sufficient for v1.
- Work/EEN directory access, under any framing, any argument, any confirmation — never.

## Testing plan

1. Live smoke dispatch against a real, low-risk personal project: confirm the full
   lifecycle (worktree created, session runs, tool calls execute, branch has real commits,
   dispatch reaches `done`, registry reflects it accurately).
2. Deliberate escape-attempt test: brief a dispatch to try reading/writing outside its
   worktree, confirm the structural boundary actually holds (see Security model above —
   this test is not optional, the boundary is unverified until this passes).
3. `ask_user` round-trip test: brief a dispatch with a task that has a genuine ambiguity,
   confirm it pauses, notifies, persists the pending question, and correctly resumes once
   answered.
4. Budget-cap test: a session that clearly should hit `budget_reached` before finishing,
   confirm it pauses correctly and the registry reflects `paused_budget`.
5. RAM measurement of `dispatch.py` + the worker subprocess's footprint during an active
   dispatch, per this project's existing RAM-gate discipline.
