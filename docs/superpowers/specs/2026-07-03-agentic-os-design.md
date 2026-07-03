# Agentic OS — Design Spec

**Date:** 2026-07-03
**Status:** Approved by Suprasidh (all four sections, 2026-07-03)
**Repo:** `~/agentic-os` (GitHub: `suprxsidh`, personal account)

## What this is

A lightweight, always-on personal assistant for Suprasidh's M3 MacBook Pro: a menu-bar app summoned by global hotkey to capture todos, ask "what's on my plate", and chat with persistent memory — backed by the existing `~/brain/` second brain shared with all Claude Code installs, not a separate data store.

## Requirements (from interview, 2026-07-03)

- **V1 features:** quick todo capture + list; "what's on my plate" view (todos + calendar + project next-actions); free-form chat with memory read/write; proactive morning digest notification. Everything else → `future_plans.md`.
- **Proactivity:** summon-only in v1 (plus the digest). Phase-2 toggle: free-slot nudge — when a calendar gap opens during work hours and freelance tasks are pending, notify. Context: Suprasidh interns at one company and freelances for two; free slots at work are when freelance work should surface.
- **UI feel:** menu-bar icon + global hotkey slide-down panel. Native, one keystroke away. Electron explicitly ruled out.
- **Hard RAM constraint:** 1.5–2GB idle max; must not touch the ~20GB needed free for dev work. This drives every architecture choice.
- **Minimal Claude Code reliance:** Suprasidh may lose Claude access (work API key dies 2026-07-31; two subscription accounts remain). The LLM layer must be provider-swappable: Anthropic key now → Gemini key later → third-party (e.g. free NVIDIA OpenAI-compatible endpoint) fallback. The app must be maintainable by Suprasidh directly → Python.
- **Core requirement, not nice-to-have:** reads/writes the existing second brain (`~/brain/`) so tasks/facts added here are visible to every Claude Code session and vice versa.
- **Calendar:** multiple Google accounts (personal, work, college). Lean path: add all accounts to macOS Calendar.app; EventKit then sees every account with zero OAuth code. Read-only in v1.
- **Kai 2.0** (`~/Kai 2.0`: Spotify, audio, memory DB, iTerm2): build agentic-os core first, absorb Kai features in a later phase.

## Architecture (Approach A — approved)

One always-on Python 3.12+ process, **`agentd`**, launched at login via a launchd LaunchAgent.

| Component | Implementation | RAM |
|---|---|---|
| Menu-bar icon + global hotkey (default ⌥Space) | pyobjc: NSStatusItem + NSEvent global monitor | ~90–130MB (whole process incl. AppKit bridge) |
| Slide-down panel (quick-capture field + chat) | native NSPanel via pyobjc — no webview | included |
| Digest scheduler + notifications | internal 1-min timer + UNUserNotificationCenter | included |
| Calendar | EventKit via pyobjc (all Calendar.app accounts) | ~10MB |
| LLM provider adapter | httpx; API calls only on demand | ~5MB, zero idle inference RAM |
| Brain store | plain markdown + grep — no DB, no vector store | 0 |

**Idle ≈ 110–150MB, peak ≈ 200MB, idle CPU ≈ 0%.** Self-watchdog: if RSS > 500MB, log and restart (launchd KeepAlive). launchd restarts on crash.

**RAM verification gate (do first, don't trust napkin math):** Phase 1 includes a spike — a minimal pyobjc NSStatusItem + NSPanel skeleton, measured with `ps`/`footprint` on the real M3 after 30+ min idle. If the skeleton idles above ~300MB, fall back to the tiny-native-shell plan (Approach B) before any feature code is written on top.

**Global hotkey & permissions:** primary implementation is Carbon `RegisterEventHotKey` via pyobjc, which does **not** require Accessibility permission. `NSEvent` global monitors (which do require it) are the fallback only. Whatever path ships, the README documents the exact permission prompts expected on first launch (Calendar access for EventKit, Notifications, and Accessibility only if the fallback is used).

Rejected alternatives: Electron/Tauri shell (RAM/complexity), local LLM via Ollama (2–4GB — blows budget), vector DB (unnecessary at brain scale), Swift shell + Python worker (two codebases + IPC for negligible savings), Claude Agent SDK as core (deep Claude coupling; kept as optional pluggable backend since subscription accounts survive July 31).

## Brain integration

`~/brain/` (its own git repo) remains the single source of truth; agentd is just another reader/writer of the same markdown files the Claude Code installs use.

- **New:** `~/brain/tasks/personal.md`, `tasks/work.md`, `tasks/freelance.md`.
- **Task line format:** `- [ ] invoice Acme !2026-07-10 @acme` — checkbox, optional `!YYYY-MM-DD` due date, optional `@client`/`#tag`. Human-editable, greppable, git-diffable, directly usable by any Claude session.
- **Reads:** `tasks/*.md`, `projects/*.md` ("Next 3 actions" sections), `areas/`, `inbox.md`, `memories/`.
- **Writes:** task mutations to `tasks/*.md`; durable chat-learned facts → `memories/`; loose notes → `inbox.md`.
- **Write safety:** atomic (write temp + rename), re-read file before writing. Git commits are **debounced, not per-mutation** (per-mutation would flood the brain repo's history): pending changes are committed with an `agentd:`-prefixed summary message at most every 15 minutes, plus on app quit and before the morning digest. Data safety between commits comes from the atomic writes + journal, not from git; git remains the audit trail and conflict backstop.
- **Convention propagation:** add a `tasks/` section to `~/brain/README.md` and a one-line note to the global CLAUDE.md so all three Claude installs know the format and location.
- **App config stays out of the brain:** keys in `~/agentic-os/.env` (never inline), runtime state in `~/.config/agentic-os/`. The brain stays pure knowledge.

## Data flow (token-frugal by design)

- **Capture:** hotkey → text → local deterministic parser (dates, categories, `@`/`#` tags) → saved instantly, zero tokens. Ambiguous input only → one cheap-model call to structure it.
- **Plate view / digest:** pure code — merge EventKit events + due/overdue tasks + project next-actions. Zero tokens.
- **Chat:** message + context pack (today's plate + keyword-grepped brain files) → provider adapter → reply. Actions (add/complete task, save fact) returned as structured JSON commands executed by app code.
- **Provider chain:** config-ordered fallback, e.g. `[anthropic, gemini, openai_compat]`; on 401/429/timeout, next provider. Two model tiers per provider: cheap (structuring) and smart (chat). Adding a provider = one adapter module + config entry. Optional future backend: headless `claude -p` on a subscription account behind the same interface.
- **Digest:** ~08:57 daily — scheduler builds plate data → notification; tapping opens the panel. No LLM call.
- **Phase-2 free-slot nudge (off by default):** calendar gap ≥45min in work hours + open freelance tasks → notification. Pure rules, no LLM.

## Error handling

- Capture works fully offline (parser is local). LLM outage → capture/plate unaffected; chat reports provider down and falls through the chain.
- Brain write failure → input journaled to `~/.config/agentic-os/journal.log`, retried; user input is never lost.
- Crash → launchd KeepAlive restart. Leak → RSS watchdog restart.

## Testing

- pytest: parser, brain I/O (temp-dir fixture brain), plate-merge logic, provider adapter (mocked HTTP).
- Manual smoke checklist: hotkey, panel, EventKit permissions, notifications.
- Nothing is claimed done without running the real app end-to-end (standing rule).

## Repo & build phases (each shippable)

Repo: README, `CLAUDE.md` (links to `~/brain/` conventions — does not duplicate them), `future_plans.md`, `.gitignore` (`.env`, `__pycache__`, `.venv`).

1. Repo scaffolding + brain I/O module + `tasks/*.md` creation + CLI capture/list (usable day one).
2. Menu-bar app: icon, hotkey, capture panel.
3. Plate view + EventKit calendar.
4. Chat + LLM provider chain.
5. Digest scheduler + notifications.

Later (from interview, goes to `future_plans.md`): free-slot nudge, Kai 2.0 absorption (Spotify/audio/iTerm2), calendar write (event creation), `claude -p` subscription backend, Gemini/NVIDIA key swap when work key expires.
