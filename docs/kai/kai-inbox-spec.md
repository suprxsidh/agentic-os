# Kai approval inbox + doubt queue + build loop: spec

Decision: build one append-only queue file (`~/brain/kai/inbox.jsonl`) and one loop runner (`iterate.py`) on top of `builds.py`.
Kai runs the fix loop alone and pings him only for approve, test, decide or doubt.

## Spec card

1. What: an ask queue plus a `claude -p` loop that runs until a written done-criterion passes.
2. Scope: hobby projects only. `managers.is_een` and `managers.FREELANCE` block work and freelance.
3. Trigger: "run deck loop" in the room.
4. Cost: $1 to $3 per loop; per-project cap `loop_cap_usd` in the manager file.
5. Safety: branch per loop; never push, delete or leave the worktree.
6. Truth: the file is the state; clients only read and append.
7. Reuses: `builds.py`, `record.py` ledger, `digest.send_notification`.
8. Not built: speaks-first card (no `opening()` in `meeting.py`), cost tracking, runner, inbox.
9. First trial: `deck` (`~/opencode-projects/deck`, tests `uv run pytest -q`).
10. User: Suprasidh; room now, phone later.

## 1. Queue data model

One JSON line per event. State = the last row per `id`.

```json
{"id":"a1b2","project":"deck","run":"deck-7f3c","kind":"decide","question":"Tests pass. Merge kai/loop-7f3c into local main?","options":{"A":"merge","B":"keep branch"},"default":"B","deadline":"2026-11-14T22:00","created":"2026-11-13T23:10","status":"pending","answer":null,"answered_via":null}
```

Kinds: approve, test, decide, doubt. Status: pending, answered, expired, cancelled. Via: room, phone.

First answer wins. New `record.py` ledger kinds (not in `record.KINDS` today): `answer` (quote = question + answer, source = answered_via) and `loop` (branch, commits, cost, result). Undo works until the loop uses the answer.

## 2. The loop

| Step | Who | Ask him? |
|---|---|---|
| 1. Draft done-criterion, e.g. "pytest green, `/api/sessions` lists 3 fakes" | Kai (haiku) | approve |
| 2. Worktree `kai/loop-<id>` (`dispatch.create_dispatch_worktree`) | code | no |
| 3. Plan call: `claude -p` writes `PLAN.md`, Read/Glob/Grep only | sonnet | approve (trust 0) |
| 4. One `claude -p --resume <session_id>` per pass, fed the last test output | sonnet | no |
| 5. Kai runs tests herself each pass | code | no |
| 6. Done-criterion passes | code | test, then decide (merge A/B) |

Stop rules: 8 passes; 90 min wall time; per call `--max-budget-usd 0.50` and 15 min timeout; project cap; same test failing 3 passes; disk under 20 GB (`builds.MIN_FREE_BYTES`). Cost = JSON `total_cost_usd` (`builds.run_job` ignores it today).

Safety: reuse `builds.ALLOWED_TOOLS`, `DENIED_TOOLS` and `_job_env` (login, no keys); deny also `git branch -D`, `git clean`, `git rebase`, `rm`. `claude --help` lists no `--max-turns`, so the pass count is the turn cap. After each pass the main folder's `git status` must be clean, else stop. Kill switch: "stop loop" or file `~/brain/kai/STOP`, via `builds.stop_job` (`killpg`).

Needs him: a `DOUBT: q; A: ..; B: ..; default: A` output line, any stop rule, any test. The run saves `status: paused, waiting: <id>`. After an answer, the 5-min managers tick (`ui/scheduler.py`, also on wake) resumes with `--resume <session_id>` plus the answer.

## 3. Room UX

1. Inbox card above the thread: question, one button per option, default marked, "later".
2. Speaks-first card leads with: "Two things need you: deck test, deck doubt."
3. Notification title `Kai: deck` opens `kairoom://deck` (`digest._link_for_title`). Body: "Loop done. 14 tests green. Your 2-minute test is waiting."
4. Sass: one dry line max (`persona.md`). Max 3 unasked pings a night (18:00 to 04:00), batched, none while the room is open.

## 4. Phone contract

A home server reads and appends `inbox.jsonl`; the laptop resumes on its next tick. The engine does not change.

| Call | Shape |
|---|---|
| `GET /inbox?since=<iso>` | pending items, JSON lines |
| `POST /answer` | `{"id":"a1b2","answer":"A","via":"phone"}`; 200, or 409 when already answered |
| Text form | `deck a1b2: Merge kai/loop-7f3c? A merge, B keep (default B)`, under 280 chars; reply `a1b2 A` |

## 5. Trust ladder (`trust: 0..2` per manager file)

| Level | Auto | Asks first |
|---|---|---|
| 0 (start) | worktree, passes, tests | done-criterion, plan, test, merge |
| 1 (3 loops, 0 undos) | plan | done-criterion, test, merge |
| 2 (6 loops, 0 undos) | small doubts take the default at the deadline | test, merge |

Never auto: push, merge, delete, spending past the cap. One undo or false claim resets to 0.

## 6. Failure modes

| Failure | Her line |
|---|---|
| Login fails (401) | "Claude login failed. Loop paused, $0.40 spent." |
| Model says green, pytest red | "It claimed green. pytest says 2 failed. Not calling that done." |
| Cap or pass limit | "Hit $3 after 6 passes, same test failing. A retry with opus, B park." |

## 7. Test plan

1. Copy `deck` to the scratchpad (exclude `.claude/worktrees`); brain copy via `KAI_LEDGER_DIR`.
2. Stub `claude` via a new runner seam (`run_job` calls `subprocess.run` directly).
3. Stub cases: green on pass 2; DOUBT, answer, resume; cap hit; same failure 3 times; STOP file; `git push` denied.
4. Check inbox and ledger rows, at most 3 pings, main folder untouched.
5. Then one real supervised `deck` loop, $3 cap, one small `BUILD_PLAN.md` task.

## 8. Sonnet tasks

| Task | Owns | Size | Tokens |
|---|---|---|---|
| A (first) | new `inbox.py`, `record.py` kinds, tests | M | ~300k |
| B | new `iterate.py`, `builds.py` seam + cost, tests | L | ~400k |
| C | `meeting.py` route + inbox card, `ui/scheduler.py` resume + ping cap | M | ~300k |
| D | `RoomViewModel.swift`, `ThreadView.swift`, `Models.swift` | M | ~250k |

A fixes the schema; then B, C, D run in parallel. Total about 1.25M tokens.

## 9. Open questions

1. Who writes the done-criterion? Example: "pytest green, 3 fake sessions shown". Recommend: Kai drafts, you approve.
2. Max unasked pings a night? Example: loop done, doubt, cap hit. Recommend: 3, batched.
3. On merge "A", does Kai merge into local main (never push)? yes/no. Recommend: yes.
4. At the deadline, take the default or wait? A or B. Example: doubt "dark or light". Recommend: wait at trust 0.

Suggestions (not done): sandbox `claude` with the `dispatch` seatbelt.
