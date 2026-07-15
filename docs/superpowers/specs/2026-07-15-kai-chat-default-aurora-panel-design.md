# Kai panel v2 — chat by default, aurora UI, calmer persona

**Date:** 2026-07-15
**Status:** approved by Suprasidh (this session)
**Source of feedback:** first live persona smoke session (Kai Phase 2). Verbatim issues: chat replies render raw markdown; persona "slightly overbearing n annoying"; never addressed by name; needing `?` before chatting is annoying — wants to text her directly. Follow-up: the v5 aurora mockup is signed off ("the fancy glowing interface") and should become the real ⌥Space panel. This closes the v5-r3 verdict loop from the visual-redesign brainstorm.

## Goals

1. Plain text in the panel talks to Kai. Task capture still works, instantly, without an API call.
2. Kai's replies render formatted (bold/italic/bullets), not raw markdown.
3. Persona: same character, lower volume. And she actually uses his name.
4. The ⌥Space panel is the v5 aurora/nucleus interface, wired to real data and the real LLM.

## Non-goals

- TTS (parked ask-first idea in future_plans.md).
- Provider swap / free-key canary (Phase 0 Task 2, parked until keys are pasted; hard deadline Jul 31).
- Any change to distill/journal/context-pack (Phase 2 memory internals stay as merged).

## Section 1 — Routing: chat is the default

**Files:** `src/agentic_os/parser.py`, `src/agentic_os/ui/panel.py`

New predicate in parser.py:

```
looks_like_capture(raw: str) -> bool
```

True iff the text contains capture grammar: `!` date token (`!YYYY-MM-DD`, `!today`, `!tomorrow`, `!<weekday>`), `@client`, or `#tag`. Reuses the token patterns `parse_capture` already recognises — one source of truth; do not write a second regex vocabulary.

`panel.py` submit order becomes:

1. `/plate` → board refresh (unchanged)
2. `yes` / `ok` with pending proposals → confirm flow (unchanged)
3. `?`-prefixed → chat (kept as explicit backcompat escape hatch; strips the `?`)
4. `looks_like_capture(raw)` → `_capture_` (instant, deterministic, no API call)
5. **everything else → `_chat_`** (was: capture)

Un-markered task-ish text ("buy milk") goes to Kai; she can persist it via her existing `add_task` action in `chat.py` — no new machinery. Input placeholder text updates to reflect the new contract (e.g. "talk to Kai — !date @client #tag to capture").

**Risk accepted:** a capture typed with markers misspelled (`!tmrw`) becomes a chat message instead of a task. Kai's add_task path is the net under it.

## Section 2 — Markdown rendering for Kai's replies

**File:** `src/agentic_os/ui/board_render.py`

Chat replies currently render through the overlay path via `_esc()` only — raw `**` survives. The "Kai says" brief strip already has the correct escape-then-emphasize treatment (`_brief_line`: escape → `- ` → `•` → `**bold**` → `<strong>`, `*em*` → `<em>`).

Fix: factor `_brief_line` into a shared line renderer and apply it to Kai-reply text wherever it renders (old overlay in the interim, the aurora centre `#line` area after Section 4), one `<div>` per source line so multi-line replies keep their breaks. Escaping always happens before tag restoration — no injection surface.

## Section 3 — Persona tone-down + name address

**Files:** `~/brain/kai/persona.md` (content, not repo), `DEFAULT_PERSONA` in `src/agentic_os/persona.py` (matching tone)

- **Spine, softened:** argue only where it matters — deadlines, money, sleep, contradictions of his own stated goals. Routine exchanges get help, not pushback. No unsolicited nagging in ordinary replies.
- **Wit, rationed:** dry humor stays; roasts become occasional seasoning, not per-message.
- **Address, fixed:** the "never the same crutch twice in a row" rule taught the model that *no address* is the safest move — replace with a positive instruction: address him by name (Suprasidh, or a casual riff) in roughly every other reply; "sir"/"boss" stays rare and ironic.

**Known limitation:** the work-key gateway sometimes ignores system prompts (documented quirk). If persona doesn't land on a given reply, reword and retry before concluding the edit failed. Resolves with the provider swap.

## Section 4 — Aurora panel becomes the real ⌥Space UI

**Files:** `src/agentic_os/ui/board_render.py` (template rewrite), `src/agentic_os/ui/panel.py` (wiring)
**Source template:** `.superpowers/brainstorm/25377-1783851094/content/aurora-panel-v5-full.html` (v5-r3, signed off 2026-07-15)

- v5-full becomes the panel HTML: near-black OLED base, WebGL fbm aurora (raw fragment shader, no three.js) breathing behind Kai's words dead-centre (`#line`), schedule/tasks edge columns fed by real plate data, capture/chat field (`#say`) under her words.
- **Canned matcher deleted.** Input flows native-side through Section 1 routing; replies land in the centre area through Section 2's renderer. The mockup's greeting-on-open and capabilities/identity behavior now come from the real persona + LLM, not regexes.
- Thinking-dots animation replaces the "thinking…" overlay text (locked decision from mockup rounds).
- 40s idle self-nudge carries over as-is from the mockup.
- Pending-proposal confirm UI (buttons + yes/ok) must survive the re-skin — port, don't drop.
- **Shader lifecycle:** the rAF loop pauses when the panel hides and resumes on show (no GPU burn for an invisible window). Mockup's `prefers-reduced-motion` handling carries over.
- **RAM gate:** re-measure RSS after the WebGL panel lands; budget stays 200MB (last measured 174.7MB post-chat, pre-WebGL).

## Testing

- Unit: `looks_like_capture` truth table (each marker type, combinations, negatives incl. `?`-prefix and bare questions); submit-routing dispatch (plain → chat, markered → capture, `?` backcompat); shared line-renderer (bold/em/bullet/multi-line/escaping).
- Render: board_render output contains formatted reply HTML, no raw `**`, one div per line.
- PyObjC/WebGL behavior can't be meaningfully unit-tested (established pattern) → live smoke checklist: ⌥Space opens aurora panel, greeting, chat round-trip with formatted reply, markered capture saves task without API call, un-markered task saved via Kai's add_task, confirm-flow buttons, thinking-dots, idle nudge at ~40s, shader pauses on hide, RSS measurement.

## Sequencing

Section 3's `persona.md` edit lands immediately (brain content file, no code path). Sections 1-2 are small code changes; Section 4 is the bulk. Implementation plan via superpowers:writing-plans; tests-first per house style.
