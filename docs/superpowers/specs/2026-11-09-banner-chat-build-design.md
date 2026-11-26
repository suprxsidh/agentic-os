# Banner click opens manager chat, manager launches builds

Status: DRAFT for Suprasidh's approval. No code written.

## Spec card

1. Click a Kai reminder banner. `KaiMeetingRoom` opens with Kai and that project's manager. The cursor sits in the reply box.
2. You type in plain words. The manager answers, or acts.
3. A status word ("done", "stale", "blocked") works as today.
4. A build request ("add dark mode") makes the manager start a headless Claude Code session. You give no further go.
5. The session works in a git worktree on branch `kai/<slug>`. It never touches `main`.
6. While a build job is open, "done" is refused. Only you close a job, by saying "ready".
7. Personal projects only. EEN projects never get a session, as in the Dispatch hard rules.
8. State stays in plain files in `~/brain/kai/`. The app holds none.
9. Cost: about 300k tokens for me to build this. Each build job has its own cap (see Build jobs).
10. Not in scope: voice, Dispatch v2 cloud path, work calendar.

## Part 1: Banner click

Cause: `send_notification` in `digest.py` uses `osascript display notification`. macOS credits that banner to Script Editor, so a click never reaches our app.

Fix:
1. Register a URL scheme `kairoom://` in `KaiMeetingRoom` (set in `meeting-room/build-app.sh`).
2. `agentd` posts banners with `terminal-notifier -open kairoom://<project>`. This needs `brew install terminal-notifier`.
3. If `terminal-notifier` is missing, `agentd` falls back to `osascript` and logs one warning. Nothing breaks.
4. The app reads the URL, selects that manager's seat, focuses the reply box, and acks the reminder.
5. If the app is already open, the same URL moves focus to that seat.

EEN banners still name the project only. The click path adds no text to them.

## Part 2: Chat with a manager

The reply box sends your text to the manager through the existing `managers say` call. Haiku sorts each message into one of 3 kinds.

| Kind | Example | Result |
|------|---------|--------|
| Status word | "done" | Existing `managers reply` rules, plus the gate in Part 4 |
| Question or note | "what is left on boardom?" | Manager answers from its file |
| Build request | "add dark mode to boardom" | Starts a build job (Part 3) |

If the kind is unclear, the manager asks you one short question. It never guesses into a build.

## Part 3: Build jobs

When you ask for a build, the manager does 5 things:
1. Checks the project against `is_allowed_project_path` (`dispatch.py:178`). If it fails, the manager refuses and says why.
2. Checks fewer than 2 jobs run now (the existing Dispatch limit).
3. Makes a worktree with `create_dispatch_worktree` (`dispatch.py:191`).
4. Writes the job file `~/brain/kai/builds/<project>-<id>.md`: request, branch, model, cap, status.
5. Starts `claude -p` in that worktree, in the background, and shows the job in the room with a Stop button.

My choices, which you can change:

| Setting | Value | Why |
|---------|-------|-----|
| Model | Sonnet 5.5 | Fits most features |
| Model for hard jobs | Opus 5.5, chosen by the manager (redesign, many files, multi-day) | Costs more, so rare |
| Gemini | Only when you ask by name. Key read from `.env`, never pasted | Your instruction |
| Cap | `--max-budget-usd 5` for Sonnet, 10 for Opus | Matches the $5 Dispatch v2 cap |
| Permissions | `--permission-mode acceptEdits`, tools limited to the worktree | Never `--dangerously-skip-permissions` |
| Brief | Manager writes it from your words, the project `CLAUDE.md`, and `future_plans.md` | You said you only give the go |

When the session ends, `agentd` sets the job to `finished`, saves the last message as a summary, and posts a banner. The banner opens the room on that manager.

## Part 4: The "done" gate

Job states: `running`, `finished`, `ready`, `stopped`, `failed`.

1. "Done" is refused while any job is `running`, `finished` or `failed`.
2. The manager says why: "boardom has a build job: dark mode, finished, waiting for you."
3. Only your word "ready", or a signed phone tap on the Ready card (changed 2026-11-26), moves `finished` to `ready`. The session ending never does it.
4. "Stopped" jobs (you pressed Stop) do not block "done".
5. Kai never marks a job `ready`. This follows the existing rule: only you verify.

The gate lives in the Python managers code, not the Swift app. The CLI and the room then obey the same rule.

## Files changed

| File | Change |
|------|--------|
| `src/agentic_os/digest.py` | Banner sender with click URL and fallback |
| `src/agentic_os/managers.py` | Message sorting, job states, done gate |
| `src/agentic_os/builds.py` (new) | Start, stop and watch headless sessions |
| `src/agentic_os/cli.py` | `agentic managers build\|ready\|stop` |
| `meeting-room/build-app.sh` | URL scheme in the app info |
| `meeting-room/Sources/**` | Open URL, select seat, show jobs and Stop |
| `tests/` | Gate, EEN refusal, concurrency limit, URL parsing |

## Checks before I say done

1. Post a real banner, click it, and see the right seat open. Screenshot as proof.
2. Say "done" with a job open, and see the refusal.
3. Run one real build job on a tiny change in `boardom` (branch only) and watch it reach `finished`.
4. Try an EEN project name and see the refusal.
5. Check `df -h ~` before each worktree is made. Stop under 20 GB free.

## Decisions (Suprasidh, 2026-11-09)

1. `terminal-notifier`: my call. I install it with brew.
2. Build starts at once, with a Stop button.
3. First live job: the `boardom` naming fix, branch only.
4. Opus: the manager chooses it when needed.
