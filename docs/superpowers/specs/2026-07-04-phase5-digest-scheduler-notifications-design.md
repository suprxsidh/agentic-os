# Phase 5: digest scheduler + notifications + launchd LaunchAgent

Approved 2026-07-04. Parent spec: `docs/superpowers/specs/2026-07-03-agentic-os-design.md`. Follows Phase 4 (chat + provider chain), which is fully merged and tested.

## Scope

One thing only: a once-a-day "morning digest" macOS notification showing the same info as `agentic plate` (overdue/due-today tasks, calendar events, project next-actions), plus a launchd LaunchAgent so `agentd` starts automatically at login instead of being run manually in a terminal.

Explicitly out of scope: live/ad-hoc notifications (e.g. "task just became overdue"), UI redesign of the panel (parked in `future_plans.md`).

## Components

**`src/agentic_os/digest.py` (new module)**

- `should_fire(now: datetime, digest_time: time, last_fired: date | None) -> bool` — pure function. Fires once `now`'s date is after `last_fired` and `now`'s time-of-day is at or past `digest_time`. Wall-clock based, not `sleep()`-based, so it survives system sleep and catches up correctly (e.g. Mac asleep at 8am, wakes at 9am → still fires once).
- `build_digest_text(store, brain_root, events, today) -> str` — calls Phase 3's `build_plate` and condenses the result into a notification-sized body (counts + top items; macOS truncates long notification bodies regardless).
- `send_notification(title: str, body: str) -> None` — `subprocess.run(["osascript", "-e", script])`. No `shell=True`; the AppleScript literal is built with proper escaping, not raw string interpolation.
- State: `state_dir() / "digest_state.json"`, e.g. `{"last_fired": "2026-07-04"}`. `state_dir()` already exists in `config.py`.

**Scheduler wiring in `src/agentic_os/ui/app.py`**

- One `NSTimer` (60s interval), started in `applicationDidFinishLaunching_`, calling a new `checkDigest_` method.
- `checkDigest_` spawns a `threading.Thread` that does the actual check-and-send. Unlike the chat/plate panel code, this thread never touches AppKit (no NSPanel updates), so it does **not** need `performSelectorOnMainThread_withObject_waitUntilDone_` — it just fetches calendar events, builds text, and shells out to `osascript`, all off the main thread.
- If `CalendarAccessDenied` is raised, the digest still fires with tasks+projects only and a note that calendar access was denied (mirrors how `cli.py`'s `plate` command already separates this case from other errors).
- If digest building fails for any other reason: log to stderr, still mark `last_fired = today` (skip that day rather than retrying every 60 seconds). Trade-off: a transient failure means that day's digest is silently missed. Accepted for v1 — no retry/backoff logic.

**New `.env` var:** `DIGEST_TIME=08:00` (default `08:00`, 24h `HH:MM`), loaded the same way as existing config (`load_env` / `os.environ`).

**launchd LaunchAgent**

- `packaging/com.suprasidh.agentd.plist`: `Label` = `com.suprasidh.agentd`, `ProgramArguments` points directly at `.venv/bin/agentd` (skips `uv run`'s dependency-resolution overhead on every login), `RunAtLoad=true`, `KeepAlive=true`, stdout/stderr to `~/Library/Logs/agentd.log`.
- No secrets in the plist — `agentd` still loads `.env` itself via the existing `load_env()`; the plist only needs to launch the binary.
- `scripts/install_launchagent.sh`: substitutes the absolute repo path into the plist template, copies it into `~/Library/LaunchAgents/`, runs `launchctl bootstrap`/`load`. One command instead of manual plist editing.

## Data flow

1. Timer ticks every 60s → `checkDigest_` → background thread.
2. Thread reads `last_fired` from state file, calls `should_fire(now, digest_time, last_fired)`.
3. If true: fetch today's calendar events (same EventKit path as `agentic plate`), `build_plate`, `build_digest_text`, `send_notification`, then write `last_fired = today`.
4. If false: thread exits immediately, nothing happens until the next tick.

## Error handling

- EventKit denied → digest fires without calendar section (not a crash, not a skip).
- Any other exception during digest build → logged, `last_fired` still updated to avoid a 60-second retry storm; digest is skipped for that day.
- `send_notification` failures (e.g. `osascript` missing/blocked) are logged the same way; they don't crash `agentd`.

## Testing

- Unit tests (pytest) for `should_fire`, digest text formatting, and state load/save, using the existing `AGENTIC_BRAIN`/`AGENTIC_STATE`-tmp-dir pattern from earlier phases.
- `send_notification` tested by mocking `subprocess.run` — assert the right command is built, not that a real banner appears.
- launchd plist: manual-only verification (load it, `kill -9` the running `agentd`, confirm it respawns via `KeepAlive`; confirm `RunAtLoad` on a fresh login).
- Manual smoke test: set `DIGEST_TIME` a minute or two in the future, launch `agentd`, confirm a real notification banner appears with correct content, and confirm the state file update prevents it firing twice.

## RAM impact

None expected — no new heavy dependencies. `osascript` is a subprocess call (like existing EventKit/git subprocess usage patterns elsewhere in the app), not an in-process library. Re-measure idle RSS during the manual smoke test regardless, per the standing RAM-gate discipline.
