# Smart LLM layer + NL calendar write (sub-project B1) — spec

Approved verbally 2026-07-06 (design presented in-session; approaches weighed, fenced-actions
extension chosen over native tool-use APIs and a two-stage router). Sub-project B2
(auto-scheduling) gets its own spec after B1 ships. Kai absorption stays parked; B1's action
registry is the integration seam it will use.

## What this is

Upgrade the panel chat from single-shot to a conversation, and let it write to the real
calendar from natural language: create events immediately, move/rename/cancel them behind a
confirm step. Add cross-session distilled memory and an action registry that makes future
actions (Kai's `play_music`, B2's scheduling proposals) one-entry additions.

## Requirements (from interview, 2026-07-06)

- Conversation memory while the panel is open ("actually make that 3pm" works); closing the
  panel ends the conversation. Chosen over until-restart and timed-expiry.
- Calendar CRUD by talking: create, move, rename, cancel.
- Confirm edits/deletes only: creates execute immediately; any mutation of an existing event
  shows a proposal strip first. Chosen over confirm-everything and confirm-nothing.
- New events land on a `DEFAULT_CALENDAR` (named in `.env`); saying "on my work calendar"
  overrides per event. Chosen over infer-from-context and always-ask.
- Cross-session memory: finished conversations are distilled into `~/brain/memories/` so
  tomorrow's chat knows the gist of today's.
- Tier routing: conversation runs on the smart tier (as today); distillation runs on the
  cheap tier. No two-stage parse router (rejected as unearned complexity).
- Provider-agnostic: everything works over plain text completion on any provider in the
  chain (Anthropic key dies 2026-07-31; Gemini/NVIDIA must work identically). This is why
  fenced-actions won over native tool-use APIs.

## Architecture

### `actions.py` (new) — the action registry

```python
@dataclass
class ActionSpec:
    handler: Callable[..., str]     # executes, returns a user-facing result line
    policy: str                     # "immediate" | "confirm"
    describe: Callable[[dict], str] # one-line human summary for confirm strips

ACTIONS: dict[str, ActionSpec]
```

Registered at import: `add_task`, `complete_task`, `save_fact` (moved out of `chat.py`'s
if/elif, behavior unchanged, `immediate`), `create_event` (`immediate`),
`update_event` (`confirm`), `delete_event` (`confirm`). Unknown action names raise
`ValueError` exactly as today. The registry is the Kai/B2 seam: adding an action is one
`ActionSpec` entry plus its handler, no `chat.py` changes.

### `calendar_write.py` (new) — EventKit write layer

Mirror of `calendar_source.py`'s shape. Uses the modern `requestFullAccessToEvents`
API (macOS 14+; the deprecated `requestAccessToEntityType_` in the read path is a known
ledger follow-up, not worsened here). Raises `CalendarWriteDenied` on denied/timed-out
access — distinct from read denial, never conflated with success.

- `create_event(title, start, end, calendar_name=None) -> str` — writes to the calendar
  named `calendar_name`, else `.env`'s `DEFAULT_CALENDAR`, else the system default
  calendar. Returns a confirmation line ("created: Dentist Thu 15:00–16:00 (Personal)").
- `find_event(title, on_date, start_time=None) -> MatchResult` — case-insensitive title
  containment + date, optionally narrowed by start time. Returns exactly-one / none /
  ambiguous (with the candidates). Zero or >1 → the caller surfaces it; **never guess**.
- `update_event(match, *, new_title=None, new_start=None, new_end=None) -> str`
- `delete_event(match) -> str`

All datetimes are naive local (consistent with `calendar_source.py`).

### `chat.py` (rework)

- `handle_chat_message(store, brain_root, chain, events, message, today,
  history: list[ChatMessage] | None = None) -> ChatResult` — history is the prior turns
  (user and assistant), threaded into the provider call before the new message.
- `ChatResult` gains `pending: list[PendingAction]` where
  `PendingAction = (id: int, action_dict: dict, description: str)`.
- Executing the parsed actions block: `immediate` actions run inline exactly as today;
  `confirm` actions become `PendingAction`s (described via the registry's `describe`),
  returned instead of executed.
- `execute_pending(pending_action) -> str` — module function the panel calls on confirm.
- System prompt extended: documents the three calendar actions with their JSON shapes
  (ISO datetimes, optional `calendar` field on create), states that update/delete are
  proposals the user must confirm, and instructs the model to reference existing events
  by title + date/time as shown in the context pack. Existing actions unchanged.
- Ambiguous/missing event matches surface as an "error executing action: …" line in
  `actions_taken` (existing pattern) — the model sees it next turn and can ask which one.

### `distill.py` (new) — cross-session memory

`distill_conversation(chain, history, today) -> None`: if the history has at least one
user+assistant exchange, one cheap-tier call summarizes it into 1–3 bullet lines, appended
to `~/brain/memories/chat_log.md` under a `## YYYY-MM-DD` header (header reused if the day
already has one). **Best-effort: every failure (no provider, network, quota) is silent.**
No LLM call happens when no conversation occurred — capture and board stay zero-LLM.
The context pack's existing brain grep covers retrieval; no new read path needed.

### `ui/panel.py` (delta)

- `self.chat_history: list[ChatMessage]` — appended per exchange, passed to
  `handle_chat_message`; cleared when the panel closes.
- `self.pending_actions: list[PendingAction]` — replaced by each chat result; cleared on
  panel close (a confirm can never fire against a stale conversation). Rendered into the
  overlay strip with a confirm button per item; the button's JS posts
  `{action: "confirm_pending", id: N}` through the existing `board` message handler
  (needs the handler's key extraction restructured per the ledger's informational note —
  `confirm_pending` has `id`, not `category`/`index`). Typing `yes`/`ok` (case-insensitive, exact match on the
  whole input) confirms the newest pending item **only when one exists**; with nothing
  pending it falls through to plain capture like any other text.
- Panel close (`toggle()` hide path) fires `distill_conversation` in a daemon thread with
  the outgoing history, then clears state.
- Confirm path: `execute_pending` in a daemon thread → board rebuild with the result line
  as overlay (existing generation-counter machinery handles ordering).

### `board_render.py` (delta)

`render_board` gains `pending: list[tuple[int, str]] | None = None` (id, description);
renders them in the overlay strip as rows with per-row confirm buttons. All text escaped
as everywhere else.

## Data flow

"push my 2pm to tomorrow" → panel appends to history → `handle_chat_message` (context pack
+ history + message) → reply + `update_event` action → registry policy `confirm` →
`PendingAction` described as "Move 'standup' to 2026-07-07 14:00" → overlay strip with
confirm button → click (or "yes") → `execute_pending` → `calendar_write.update_event` →
board rebuild shows the moved event + result strip.

## Error handling

- `CalendarWriteDenied` → strip says calendar write access is needed via System Settings →
  Privacy & Security; reads keep working; no crash.
- Ambiguous/zero event match → error line in `actions_taken`, model can clarify next turn.
- Provider failure mid-conversation → error strip; history preserved; user retries.
- Distillation failures: silent, always.
- All existing threading rules apply (network/EventKit off main thread, bound-method
  marshaling, generation counter).

## Testing

- pytest: registry contents/policies, dispatch through the registry (existing chat action
  tests keep passing), pending-vs-immediate split, `execute_pending`, event matching
  (exact / none / ambiguous / time-narrowed) against a faked EventKit boundary, history
  threading into the provider call (fake chain records messages), distill formatting +
  day-header reuse + silence-on-failure, renderer pending-row escaping.
- Manual smoke: real TCC full-access prompt, real create/move/cancel round-trip visible on
  the board, confirm button + "yes" path, distill file appearing after a real conversation.
- Scripted real-API checks (Phase 4 style): the model actually proposes (not executes)
  edits, actually emits valid create_event JSON from casual phrasing.

## Rejected alternatives

- Native tool-use APIs (per-provider schema layers right before a forced provider swap).
- Two-stage cheap-parse router (second round-trip + misroute failure mode, unearned).
- Confirm-everything / confirm-nothing (friction vs. trust — see requirements).
- Calendar inference from event content (silently-wrong-calendar events).
