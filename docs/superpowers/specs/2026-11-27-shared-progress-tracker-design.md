# Shared progress tracker (spec)

Decision: every job gets one JSON stage file in `~/.claude/run-status/`, written only by the code that runs the work.
The Kai build runner, `eta`, the statusline, the phone card and `agentic hands` all read that one format.

## Terms

- **Stage**: one named step of a job, for example `Test`.
- **Kind**: a job family, for example `kai-build`. ETA history is kept per kind and stage.
- **Usual range**: the low and high time of the last 5 past runs of this kind and stage.

## File format

`<key>` is the Claude Code session id for `eta` jobs, and `kai-<project>-<job id>` for Kai builds.

```json
{"v": 1, "kind": "kai-build", "label": "fix login bug",
 "stages": ["Plan", "Code", "Test", "Waiting for you", "Commit", "Done"],
 "events": [{"stage": "Plan", "at": 1795000000, "usual": null},
            {"stage": "Code", "at": 1795000090, "usual": [240, 600]}],
 "result": null}
```

| Field | Meaning |
|---|---|
| `stages` | The planned stage list. May be empty for jobs that do not plan stages. |
| `events` | One entry per stage move, oldest first. The last entry is the current stage. |
| `usual` | Seconds `[low, high]`, set by the writer at the move. `null` until 3 past runs exist. |
| `result` | `null` while running, then `done`, `failed` or `stopped`. |

Writers write a temp file, then rename it.
On each stage move, the writer appends one line to `~/.claude/run-status/history.jsonl`: `{"kind", "stage", "secs"}`.
A stage may repeat, for example Test then Code then Test after a failing test.

Display rule (all readers): `<stage> <n>/<total>, <m> min`, plus `, usual <low>-<high> min` when `usual` is set.
`n` is the stage's place in `stages`. With no `stages` list, the reader drops `<n>/<total>`.

## Who writes each Kai build stage

The build runs as one `claude -p` call, so the runner cannot see Code or Test today.
The fix: `build_command` switches to `--output-format stream-json --verbose`.
`run_job` then reads tool calls line by line, and the last `result` line keeps today's fields (`result`, `total_cost_usd`, `subtype`).

| Stage | Writer (in `builds.py`) | Moment |
|---|---|---|
| Plan | `propose_job` | The plan is saved, before his yes. |
| Plan | `start_job` | The runner starts. The model reads and plans. |
| Code | `run_job` stream reader | First `Edit`, `Write` or `NotebookEdit` tool call after a non-Code stage. |
| Test | `run_job` stream reader, `run_approved_command` | A Bash call or approved step that runs `pytest`, `python -m pytest`, `node <test file>` or `npm test`. |
| Waiting for you | `run_job` end | Status becomes `needs approval` or `needs answer`. |
| Commit | `run_job` stream reader, `run_approved_command` | A `git commit` call or approved step. |
| Done | `run_job` end, `approve_and_resume` fail path, `stop_job` | Status becomes `finished`, `failed` or `stopped`. `result` records which. |

One helper `_classify(tool_name, command)` maps a tool call to a stage or to "no change".

## Writers outside builds

| Command | What it does |
|---|---|
| `eta start "<label>" <min>` | Same as today. Also writes a stage file with kind = label, stages = `[]`, first stage = label. |
| `eta start "<label>" <min> --stages "Fetch,Train,Eval"` | Same, with a planned stage list. The first stage is the first name. |
| `eta stage "<name>"` | Appends an event and a history line. A name not in `stages` is added at the end. |
| `eta done` | Same as today. Also writes a history line, sets `result`, then deletes the stage file. |

## Reader changes

1. `eta segment`: if `<key>.json` exists, print the display rule. Otherwise print today's time bar.
2. `card_text` in `builds.py`: `build_ready` and `build_info` cards add one line, for example `Plan 1 min, Code 6 min, Test 2 min`.
3. `build_status` in `hands_brain.py`: adds one line, for example `Stage: Test 3/6, 2 min, usual 1-3 min`.

## Migration and back-compat

- `eta` keeps writing the old 3-line file (label, start, minutes). `eta-agent-hook` reads its first line and keeps working unchanged.
- Old callers that never call `eta stage` get one stage, so the statusline shows `<label>, 4 min`.
- `statusline-command.sh` needs no edit. It already calls `eta segment`.
- Old Kai jobs have no stage file, so readers skip the stage line.

## Build blocks

| Block | Files it edits | Test |
|---|---|---|
| 1. Python stage library | new `src/agentic_os/progress.py`, new `tests/test_progress.py` | Write, move, finish; history append; `usual` blank at 2 runs, set at 3; display line; temp-plus-rename write. |
| 2. `eta` stage commands | `~/brain/bin/eta`, new `~/brain/bin/eta-test.sh` | Old `start`/`done`/`segment` output unchanged with no JSON; `stage` moves; `--stages` gives `2/3`; `done` deletes the file. Reads the block 1 golden JSON file to check the same format. |
| 3. Kai wiring | `src/agentic_os/builds.py`, `src/agentic_os/hands_brain.py`, new `tests/test_build_stages.py` | A fake stream with Edit, pytest and git commit calls gives Plan, Code, Test, Commit, Done. Approval gives Waiting for you. Card and `build_status` lines show. |

Block 3 imports block 1. No two blocks share a file.

## Open questions

1. Should a waiting plan (before his yes) show as `Plan` or `Waiting for you`? Example: Kai proposes "add dark mode" at 22:00, and he says yes at 23:00. Recommended: `Plan`, so the bar never jumps to 4/6 and back.
2. Should the statusline also show running Kai builds, beside the session job? Example: `Kai vyoma: Test 3/6, 2 min`. Recommended: no for now.
3. What counts as "the same" `eta` job for ETA history? Example: "dataset build" and "dataset build v2" have different labels. Recommended: kind = the label, with an optional `--kind` flag later.
4. Does a model-run `git commit` count as Commit even when tests then run again? Example: commit, then a final test run. Recommended: yes. The timeline shows Commit, then Test, and both are true.

Suggestions (not done): a running-build phone card that updates live with the current stage.

## Decisions (2026-11-27, Suprasidh)
1. Waiting plan shows as Plan. 2. Statusline does not show Kai builds yet. 3. Same job only when label matches exactly. 4. Commit stays Commit if tests rerun.
