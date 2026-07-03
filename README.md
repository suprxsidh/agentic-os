# agentic-os

Always-on personal assistant for macOS: a menu-bar app summoned by global hotkey to capture todos, see "what's on my plate" (tasks + calendar + project next-actions), and chat with persistent memory. Backed by the existing `~/brain/` second brain — the same markdown files every Claude Code session reads and writes. Not a separate data store.

## Design constraints (non-negotiable)

- **RAM:** ≤ 200MB idle for this app (machine-wide assistant budget is 1.5–2GB; ~20GB must stay free for dev work). No Electron, no local LLM, no vector DB.
- **Provider-agnostic LLM:** Anthropic today, Gemini/NVIDIA (OpenAI-compatible) tomorrow — swappable in config, fallback chain on failure. The app must outlive any one provider.
- **Brain is the source of truth:** `~/brain/tasks/*.md`, `projects/*.md`, `memories/`, `inbox.md`. A todo added here is visible to every Claude Code session, and vice versa.
- **Token-frugal:** capture and plate view are pure code (zero LLM calls); the LLM is only for chat and ambiguous parses.

## Architecture

Single Python 3.12+ daemon (`agentd`), launchd LaunchAgent at login:
pyobjc menu bar + NSPanel UI, Carbon `RegisterEventHotKey` hotkey (no Accessibility permission), EventKit calendar (all accounts in Calendar.app), internal scheduler for the morning digest, thin httpx LLM adapter.

Full spec: [`docs/superpowers/specs/2026-07-03-agentic-os-design.md`](docs/superpowers/specs/2026-07-03-agentic-os-design.md)

## Permissions expected on first launch

- **Calendars** (EventKit) — for the plate view and digest
- **Notifications** — for the morning digest
- Accessibility is NOT required unless the hotkey fallback path is in use

## Status

Pre-implementation. Phase 1 (brain I/O + CLI capture) in progress — see `future_plans.md` for the roadmap and parked ideas.
