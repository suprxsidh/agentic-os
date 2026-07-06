# Board UI — panel redesign (spec)

Approved verbally 2026-07-06. Sub-project A of two (B = smart LLM layer + natural-language
calendar write, spec'd separately after A ships). Voice input explicitly deferred to a later
phase — parked in `future_plans.md`.

## What this is

Replace the panel's plain text-field-plus-text-view with a visual board: today's calendar
as a vertical timeline (free gaps visible) on the left, tasks grouped overdue / due today /
by project on the right, native input bar on top for capture / chat. Chat replies and
capture confirmations appear in an overlay strip inside the board rather than a separate
output view.

## Requirements (from interview, 2026-07-06)

- Prettier interface — current panel reads as a debug tool, wants a real app.
- Day timeline + task list layout (chosen over card dashboard and chat-first layouts).
- Overlay strip for chat/capture feedback (chosen over tabs and collapsing-board options).
- Tasks completable from the board (checkboxes).
- Board data refreshes immediately after any action.
- Text input only this phase. Voice = later phase. macOS system dictation works into the
  native input field today at zero cost; that's the interim answer.

## Architecture (Approach 1 — WKWebView board, approved)

Native NSPanel keeps a native NSTextField input bar at top. Below it, a WKWebView renders
the board from a self-contained local HTML string (no external assets, no CDN, works
offline). WKWebView is the system WebKit framework via pyobjc — not Electron; no new pip
dependency.

New/changed units:

- **`board.py` (new, pure Python)** — takes plate inputs (tasks, calendar events, project
  next-actions) and produces a `BoardModel`: timeline slots with events placed and free
  gaps computed, plus task groups (overdue / due today / per project). Timeline span
  defaults to 08:00–20:00 and stretches to include any event that starts earlier or ends
  later. No UI imports. Fully unit-testable.
- **`ui/board_render.py` (new) + HTML/CSS template** — `BoardModel` → complete HTML
  document string. Dark-mode aware via CSS `prefers-color-scheme`. Overlay strip is a div
  in the same document: shown with a message when there's chat/capture feedback, absent
  otherwise. Checkboxes carry `data-category`/`data-index`; a small inline script posts
  `{action: "complete_task", category, index}` through
  `window.webkit.messageHandlers.board.postMessage(...)`.
- **`ui/panel.py` (rework)** — input bar keeps capture and `?chat` behavior; `/plate`
  becomes an explicit board refresh (the board already *is* the plate view, so the command
  stays as a cheap manual re-sync rather than being retired). Output view replaced by the
  WKWebView. Registers a
  `WKScriptMessageHandler` named `board`; on `complete_task` it completes the task via
  `BrainStore`, then rebuilds and reloads the board. Panel grows to ~680×520; anchoring
  and level/collection-behavior rules unchanged.
- **Panel size/geometry** — same `compute_panel_origin` logic, larger dimensions.

## Data flow (rebuild-from-source, no incremental state)

Open panel → fetch events off main thread (existing pattern) + read brain → `board.py`
builds model → `board_render` produces HTML → `loadHTMLString_baseURL_` on main thread.
Every action (capture, checkbox complete, chat action) mutates the brain first, then
rebuilds the whole board from source. Nothing incremental to drift out of sync.

Chat runs off the main thread as today; the reply is injected as the overlay strip in a
full re-render. All main-thread marshaling uses bound methods, never string selectors
(hard constraint, see CLAUDE.md).

## RAM gate (Task 0 — hard gate, do first)

Embed an empty WKWebView in the real panel, run `agentd` 30+ min idle, measure RSS.
Current idle baseline is ~92MB; WebKit's helper process is expected to add 40–70MB.
**Total under 200MB → proceed. Over → fall back to Approach 2 (pure AppKit board:
custom NSView timeline drawing + NSStackView task cards) with the same `board.py` data
model.** `board.py` and its tests are webview-agnostic and are safe to build in parallel
with the spike.

## Error handling

- Calendar denied/failed → timeline column renders a "calendar unavailable" note; tasks
  still render fully. Board must work offline with zero LLM calls (v1 constraint).
- Chat/provider errors render in the overlay strip, never crash the panel.
- HTML render failure (should be impossible — pure string formatting) degrades to a
  `<pre>` dump of the plate text so the panel is never blank.
- Task-complete message with a stale index (list changed since render) surfaces the error
  in the overlay strip and re-renders.

## Testing

- pytest: `board.py` — gap computation (empty day, back-to-back events, overlapping
  events, events outside work hours), task grouping, stable ordering.
- pytest: `board_render.py` — structural assertions on the HTML string (event titles
  present, checkbox data attributes correct, overlay strip present/absent, no external
  URL references anywhere in the document).
- Manual smoke checklist: RAM gate numbers, checkbox completes a real task, capture
  confirmation appears in strip, `?chat` round-trip, dark/light mode, panel over
  fullscreen apps, dictation into the input field.

## Rejected alternatives

- **Pure AppKit board** — kept as the documented fallback if the RAM gate fails, not the
  primary: pretty in raw AppKit is slow, fiddly work and every future polish pass costs
  the same again.
- **Board as localhost browser page** — breaks the hotkey-summoned-panel model; schedule
  shouldn't live in a browser tab.
- **Electron/Tauri** — already rejected project-wide (RAM).
