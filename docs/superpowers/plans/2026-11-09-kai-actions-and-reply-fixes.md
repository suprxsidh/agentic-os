# Kai Actions and Reply Fixes: Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** Kai can really close or change projects when asked. Managers stop claiming actions. Replies are complete, selectable and honest.

**Spec:** this file. Source: Suprasidh asked Kai to "close 4 projects and remind me what the other 2 are" (2026-11-09). Nothing closed, yet 4 managers said "Project closed." All 6 stayed `stale`.

**Tech:** Python (`uv run pytest -q`), Swift 6 (`swift test` in `meeting-room/`).

## Global constraints

- Branch `kai-room-fixes`, worktree `~/agentic-os-kai-room-fixes`. Stage named files only. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- EEN projects never reach a model and are never acted on (`meeting.candidates` already excludes them).
- Kai acts only through `managers.reply(brain_root, project, word, today)`. The build gate in it stays; a refusal is reported, never skipped.
- Outcome text comes from what the code did, never from model words.
- Run `df -h ~` before `build-app.sh`. Do not launch the app.

## Review focus

| Condition | Expected |
|-----------|----------|
| Model names a project not in the candidate list | Ignored, listed as "not found" |
| Model returns more than 8 actions | Only the first 8 run, the rest listed as skipped |
| Owner names no projects ("close 4 projects") | No action. Kai lists candidates with what each is and asks which |
| Project has an open build job | Refused with the gate's message, other projects still run |
| Model reply has key `laziness` or `😴 Laziness` | Still matches project `Laziness` |

## Task 1: Kai actions, honest managers, better digest, retry (Python)

**Files:** create `src/agentic_os/kai_actions.py`, `tests/test_kai_actions.py`; modify `src/agentic_os/meeting.py`, `src/agentic_os/managers.py` (`digest`), `src/agentic_os/cli.py` (`kai` verb output), tests in `tests/test_meeting.py`, `tests/test_managers.py`.

**Produces:**
```python
ACTION_WORDS = managers.REPLY_WORDS          # active stale blocked done closed home
MAX_ACTIONS = 8
def looks_like_action(text: str) -> bool     # regex: close|closed|done|finish|archive|block|unblock|park|reactivate|wake|mark
def parse_actions(reply: str, names: list[str]) -> tuple[list[tuple[str, str]], str]  # ([(project, word)], say)
def run_actions(brain_root, actions, today) -> list[dict]  # [{"project","word","ok","message"}]
def summarize(results: list[dict]) -> str    # "Closed: A, B. Refused: C (reason)."
def kai_act(brain_root, text, chain, today) -> dict | None  # None = no action; else kai_route-shaped dict + "actions"
```

- [ ] Failing tests (names and assertions):
  - `parse_actions('{"actions":[{"project":"gravbox","word":"closed"}],"say":"ok"}', ["gravbox"])` returns `([("gravbox","closed")], "ok")`; a project not in `names` or a word not in `ACTION_WORDS` is dropped; invalid JSON returns `([], "")`; keys match case-insensitively and ignoring leading emoji or spaces (`"😴 Laziness"` matches `Laziness`).
  - `run_actions` with 10 pairs runs 8 and returns 2 results with `ok False` and message "skipped: limit 8"; a gate `ValueError` gives `ok False` with its message and later pairs still run; a success changes the band on disk (`closed` gives `hard_completed`).
  - `summarize` of mixed results names closed and refused projects exactly, with no model words.
  - `kai_act` with a fake chain returning an action JSON closes the project on disk and returns `actions` with `ok True`; with `{"actions":[],"say":"Which four? ..."}` it returns a dict whose `note` is the say text and nothing changes on disk; `looks_like_action("what is gravbox")` is False so `kai_route` runs as before (no extra model call).
  - `kai_act` prompt contains each candidate as `name [band] <digest>` and tells the model: act only on projects the owner names or a clear rule; if unclear, list the candidates with one line on what each is and ask which.
  - `managers.digest` output starts with `What: <note H1 text>` (leading `#` and spaces stripped, max 120 chars); the Laziness-style note gives `What: 😴 Laziness — Auto Skip Chrome extension`; a note with no H1 behaves as before.
  - `_CHAT_SYSTEM` and `_MANY_SYSTEM` contain "You cannot change, close, build or schedule anything" and "Never say you did".
  - `say_many`: reply missing one project key triggers exactly one retry call for the missing projects; if still missing the line is `NO_ANSWER_LINE` ("No answer came back from the model. Ask again."), not `FALLBACK_LINE`'s old text; a reply with all keys makes one call only.
  - `MAX_REPLY_CHARS == 600`.
  - CLI `kai` verb JSON gains `"actions": [...]` (empty list when none), existing keys unchanged.
- [ ] Run `uv run pytest tests/test_kai_actions.py tests/test_meeting.py tests/test_managers.py -q`: FAIL. Implement. `meeting.kai_route` calls `kai_act` first when `looks_like_action`; a non-None result is returned as is. Run: PASS. Full suite with `--continue-on-collection-errors` (known base: 4 failures, 6 EventKit collection errors). Commit.

## Task 2: Complete, selectable replies (Swift)

**Files:** modify `meeting-room/Sources/MeetingRoom/TableView.swift`, `RankedView.swift`, `AskStrip.swift`, `InputBar.swift`, `Models.swift`; test `Tests/MeetingRoomTests/`.

**Consumes:** the `kai` JSON now has `actions`. Add `public struct KaiAction: Decodable, Equatable, Sendable { project, word: String; ok: Bool; message: String }` and `actions: [KaiAction]` on `KaiReply` (default `[]` when absent).

- [ ] Failing tests: `KaiReply` decodes with and without `actions`; `ReplyText.needsExpand("short") == false` and `needsExpand(<more than 140 chars>) == true` (new `public enum ReplyText` in `Models.swift`).
- [ ] Implement: add `.textSelection(.enabled)` to every reply Text (bubble, Kai note, ranked rows, ask strip, build strip, error line). Bubble: when `needsExpand`, clicking opens a popover with the full text in a `ScrollView` (max 420 wide, 320 tall, selectable). Kai note: remove `lineLimit(3)`; put it in a card of max height 160 inside a `ScrollView`. Ranked rows: `lineLimit(3)`. When `actions` is non-empty show one line per action: `✓ gravbox closed` or `✗ gravbox: <message>`.
- [ ] `swift test` passes; `bash build-app.sh` builds. Commit.
