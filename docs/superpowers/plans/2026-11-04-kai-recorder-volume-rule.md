# Kai Phase 1: Recorder + Office Volume Rule — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `agentd` logs activity events to `~/brain/kai/activity/` and runs the office volume rule (mute at office unless headphones, unmute at home), observe-only for the first 7 days.

**Architecture:** Pure-logic modules (`activity.py`, `audio.py`, `places.py`, `volume_rule.py`) with pytest tests. One new `ActivityScheduler` NSObject in `ui/scheduler.py`, same pattern as `RoutineScheduler`: NSTimer poll + NSWorkspace notifications, work on threads.

**Tech Stack:** Python, PyObjC (already installed), `osascript`, `system_profiler`. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-04-kai-ambient-audit-and-managers-design.md` (Phase 1, sections 4 and 8).

## Global Constraints

- Kai idle RSS 200 MB or less; recorder target +10 MB or less over today's ~50 MB.
- All state in `~/brain`, human-readable. Never save window titles, URLs or file contents.
- Activity logs kept 90 days, never committed (add `kai/activity/` to `~/brain/.gitignore`).
- JSON state reads catch `TypeError` too (CLAUDE.md rule). Subprocess calls as arg lists, never `shell=True`.
- After touching `ui/`, run `.venv/bin/python -c "import agentic_os.ui.app"` (pytest does not import the UI).
- PyObjC naming rules from CLAUDE.md (trailing underscores = arg count; multi-word helper names).
- Deferred from spec §4 to Phase 2: browser domain and project folder (both need Automation/Accessibility permission).

## Review Focus

1. Virtual output devices (eqMac shows transport `usb`, BlackHole `virtual`) must count as speakers, not headphones.
2. Network flaps: place must read the same on 2 polls in a row before the rule acts.
3. Already muted when the rule mutes: no action, no override counted.
4. Wake from sleep at the same place: no new action.
5. Corrupt or non-dict rule JSON: reset to defaults, never crash `agentd`.

---

### Task 1: Activity log

**Files:** Create `src/agentic_os/activity.py`, `tests/test_activity.py`. Modify `~/brain/.gitignore`.

**Interfaces — Produces:**
- `categorize(app_name: str) -> str` returns one of `editor, terminal, browser, chat, other`.
- `append_event(brain_root: Path, now: datetime, kind: str, **fields) -> None` writes one JSON line `{"t": iso, "kind": kind, ...}` to `kai/activity/YYYY-MM-DD.jsonl`.
- `prune(brain_root: Path, today: date, keep_days: int = 90) -> int` deletes older day files and returns the count.

- [ ] Tests: `categorize("Antigravity IDE") == "editor"`, `"iTerm2"`/`"Terminal"`/`"Ghostty"` → `terminal`, `"Arc"`/`"Google Chrome"`/`"Safari"` → `browser`, `"Slack"`/`"Microsoft Teams"` → `chat`, `"Finder"` → `other`. Append 2 events, file has 2 valid JSON lines. Prune with files 91 and 89 days old removes 1.
- [ ] Run `pytest tests/test_activity.py -q`, expect FAIL; implement; expect PASS.
- [ ] Append `kai/activity/` to `~/brain/.gitignore` with a one-line comment.
- [ ] Commit `feat(activity): event log with categories and 90-day prune`.

### Task 2: Audio state

**Files:** Create `src/agentic_os/audio.py`, `tests/test_audio.py`.

**Interfaces — Produces:**
- `@dataclass(frozen=True) AudioState: volume: int, muted: bool, device: str, headphones: bool`
- `parse_volume_settings(text: str) -> tuple[int, bool]` parses `output volume:50, ..., output muted:false`.
- `parse_default_output(json_text: str) -> tuple[str, str]` returns `(name, transport)` of the item with `coreaudio_default_audio_output_device == "spaudio_yes"` in `system_profiler SPAudioDataType -json`; `("", "")` if none.
- `is_headphones(name: str, transport: str, extra: set[str]) -> bool` is True if transport ends with `bluetooth`, or the name matches `headphone|airpods|buds` (case-insensitive), or the name is in `extra`. Everything else counts as speakers.
- `load_extra_headphones(brain_root: Path) -> set[str]` reads `kai/headphones.txt`, one device name per line.
- `read_audio(brain_root: Path) -> AudioState | None` runs both probes (each about 0.13 s) and returns None on any failure.
- `set_muted(muted: bool) -> None` runs `osascript -e "set volume output muted true|false"`.

- [ ] Tests: the volume string above gives `(50, False)`. A JSON fixture with "MacBook Pro Speakers" (builtin, default) gives `("MacBook Pro Speakers", "coreaudio_device_type_builtin")`. `is_headphones` is False for builtin speakers, eqMac (`usb`) and BlackHole (`virtual`). It is True for `AirPods Pro` (`bluetooth`), `External Headphones` (builtin), and for a name listed in `extra`. Bad JSON gives `("", "")`.
- [ ] Fail, implement, pass. Commit `feat(audio): volume and output-device probes`.

### Task 3: Places (office / home / other)

**Files:** Modify `src/agentic_os/routines.py:69-91`, `src/agentic_os/cli.py:163-167`. Create `src/agentic_os/places.py`, `tests/test_places.py`.

**Interfaces — Produces:**
- `load_place_macs(brain_root: Path, place: str) -> set[str]` reads `kai/{place}-macs.txt`.
- `learn_place(brain_root: Path, place: str, current: dict[str, str]) -> set[str]`
- `current_place(fingerprints: dict[str, str], brain_root: Path) -> str` returns `office`, `home` or `other`. Office wins if both match.
- `routines.load_office_macs` / `learn_office` become thin wrappers. Existing `test_routines.py` must still pass.
- CLI: `agentic routines learn-home [--confirm]`, same output style as `learn-office`.

- [ ] Tests: known office MAC gives `office`; known home MAC gives `home`; unknown gives `other`; empty home file gives `other`.
- [ ] Fail, implement, pass. Run full `pytest -q`. Commit `feat(places): home fingerprint alongside office`.

### Task 4: Volume rule

**Files:** Create `src/agentic_os/volume_rule.py`, `tests/test_volume_rule.py`.

**Interfaces:**
- Consumes `AudioState` (Task 2) and the place string (Task 3).
- Produces `@dataclass(frozen=True) Snapshot: place: str, headphones: bool, muted: bool, volume: int`.
- `load_rule(brain_root: Path, today: date) -> dict` reads `kai/rules/office-volume.json`. On a missing or bad file it writes defaults: `{"version": 1, "mode": "observe", "observe_until": today+7d, "last_fire": null, "fires": 0, "would_fires": 0, "overrides": 0}`.
- `save_rule(brain_root: Path, rule: dict) -> None`
- `step(rule: dict, prev: Snapshot | None, cur: Snapshot, stable_place: bool, now: datetime) -> tuple[dict, str | None, list[dict]]` returns the updated rule, the action to execute (`"mute"`, `"unmute"` or None), and events to log.

Logic of `step`:
1. Act only when `stable_place` is True and `(place, headphones)` differs from `prev`.
2. Target: office without headphones means muted. Office with headphones, or home, means unmuted. Other means no target.
3. If `cur.muted` already equals the target, no action.
4. If `mode == "observe"`, or `now` is before `observe_until`: no action, `would_fires += 1`, log event `rule_would`. Once `now >= observe_until`, set `mode = "live"`.
5. Live: return the action, `fires += 1`, `last_fire = {"t", "action"}`, log event `rule_fired`.
6. Override: within 30 min after `last_fire`, if the mute state flips away from what the rule set, with `(place, headphones)` unchanged: `overrides += 1`, log event `rule_override`.

- [ ] Tests: entering office without headphones while unmuted, live → `"mute"`. Office headphones connect → `"unmute"`. Entering home → `"unmute"`. Place `other` → None. Unchanged snapshot → None. Already muted → None. Observe mode → None and `would_fires == 1`. `stable_place=False` → None. Unmute 10 min after a live mute → `overrides == 1`. The same unmute at 40 min → `overrides == 0`. A non-dict JSON file → defaults.
- [ ] Fail, implement, pass. Commit `feat(volume-rule): office mute rule with observe mode and override count`.

### Task 5: Scheduler, wiring and status CLI

**Files:** Modify `src/agentic_os/ui/scheduler.py` (add `ActivityScheduler`), `src/agentic_os/ui/app.py:59-66` (start it), `src/agentic_os/cli.py` (add `activity status`).

- [ ] `ActivityScheduler`: an NSTimer polls every 15 s on a thread. It runs `read_audio`; place comes from `office.current_fingerprints()` every 60 s. It keeps the last 2 place reads for `stable_place`, calls `step`, runs `set_muted` for an action, saves the rule, and appends events. NSWorkspace notifications `NSWorkspaceDidActivateApplicationNotification`, `NSWorkspaceWillSleepNotification` and `NSWorkspaceDidWakeNotification` append `app` (name + category), `sleep` and `wake` events. It also appends `place`, `audio_device`, `volume` and `mute` events on change only. It runs `prune` once a day. All exceptions are logged, never fatal.
- [ ] `agentic activity status` prints place, audio state, rule mode, `observe_until`, `fires`, `would_fires`, `overrides`, and today's event count.
- [ ] Run `.venv/bin/python -c "import agentic_os.ui.app"`, expect no error. Run `pytest -q`, expect all pass.
- [ ] Commit `feat(activity): ActivityScheduler in agentd + status CLI`.

### Task 6: Live verification

- [ ] Record the agentd RSS before: `ps -axo rss=,command= | grep agentic-os/.venv/bin/agentd`.
- [ ] Restart: `launchctl kickstart -k gui/$(id -u)/com.suprasidh.agentd`.
- [ ] Switch apps 3 times, and change the volume once. `agentic activity status` shows events, and today's JSONL has `app` and `volume` lines with no titles.
- [ ] After 30 min idle, RSS is at most the before value + 10 MB. Write the numbers to `docs/RAM_GATE.md`.
- [ ] Update `CLAUDE.md` (one short section, 150 words or less) and `BUILD_PLAN.md`. Commit `docs: phase 1 recorder verified`.
- [ ] Manual step for Suprasidh at home: run `agentic routines learn-home --confirm`.
