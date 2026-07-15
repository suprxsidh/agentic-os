# Kai — Active Companion: Design (APPROVED 2026-07-12)

**Status: APPROVED.** Presented in chat 2026-07-12; the three flagged decisions were ruled on the same day:
1. **Anti-nag: roster model, not hard cap** — user rejected surface-max-twice-then-park as too aggressive ("more than that"). Loops stay in a roster; the evening brief rotates suggestions from it instead of repeating the same loop. Chat "drop it" still mutes. See §1.3.
2. **Dispatch v1 = visible iTerm terminals** (§1.4) — approved as specced; headless/Agent SDK is v2, August.
3. **Provider: keep the existing work key for now, no personal-key spend** — user declined the personal Anthropic key + $15/mo. Swap to free NVIDIA NIM / Gemini later (forced by 2026-07-31 key death at the latest). See §1.7 and Phase 0.

## Vision (confirmed by user, 2026-07-12)

Kai ("she") is a companion-first AI — someone to talk to, who argues with him, remembers what he said, keeps him grounded. NOT a utility. Problem: 4 jobs/internships + many personal projects → fractured focus, forgotten architectures, rubber-stamped recommendations, constant recaps. He is the chaos (no-routine, pick-by-pull nights); Kai is the continuity. Secret step 2: a successor on smart glasses later → **her mind (brain files + API calls + dispatch) must stay portable, decoupled from the macOS body.**

Core insight: **Kai doesn't do the work, she delegates.** Thin, cheap, always-on conductor (memory, conversation, noticing, dispatch); heavy intelligence rented per-task by spawning Claude Code sessions on subscription quota. Solves RAM (no local model — Kai 1.0's killer), cost, and capability ceiling at once.

## Part 1 — Runtime architecture

### 1.1 One daemon, three loops
Kai lives inside `agentd` (agentic-os). Kai 2.0 (`~/Kai 2.0`) becomes a parts donor and is archived after Phase 4.
- **Loop A — Heartbeat (initiative):** generalize `digest.py` into a 30-min tick engine. Zero-LLM observations per tick; most ticks silent. Wall-clock checks (existing sleep-survival pattern).
- **Loop B — Conversation:** existing panel chat (`chat.py` + `ui/panel.py`) + persona + episodic memory.
- **Loop C — Dispatch:** new. Registry of spawned Claude Code sessions, watcher, notifications, verification gate.

### 1.2 Memory spine (portable; all in ~/brain, git-versioned, human-readable)
| Layer | File(s) | Written by | Read by |
|---|---|---|---|
| Identity | `~/brain/kai/persona.md` | user + her | every LLM call system prompt |
| Durable facts | `~/brain/memories/*.md` | chat save_fact | context pack |
| Project state | `~/brain/projects/*.md` | wrapup, dispatch results | Noticer, context pack |
| Episodic | `~/brain/kai/journal/YYYY-MM-DD.md` | nightly distill | conversation retrieval |
| Open loops | `~/brain/kai/loops.md` | Noticer + chat | heartbeat, briefs |
| Dispatch registry | `~/brain/kai/dispatches.json` | dispatcher | watcher, briefs |

Rules: everything human-readable; daemon never holds state the files don't. persona.md instructs her to disagree citing journal entries — "she argues" = prompt property + episodic retrieval.

### 1.3 The Noticer (un-forgetter) — deterministic detection, LLM only for writing
Per tick, pure Python scans: `projects_reader.py` last-touched/blocked-on/human-waiting; `~/brain/tasks/*.md` overdue `!dates`; calendar (`calendar_source.py`); `dispatches.json`; hard sentinels (work key dies 2026-07-31, CREDS-PENDING-ROTATION age, Masters 27 deadlines). Staleness score = days-untouched × project weight × human-waiting multiplier.
- Urgent → immediate notification (existing injection-safe `send_notification`).
- Rest → **evening brief** (window ~19:00–21:00): ONE Haiku 4.5 call (~5k in/800 out ≈ $0.01/day), findings + persona + journal slice → 5-10 opinionated lines ending in a recommendation. Notification + "Kai says" strip in panel WKWebView.
- **Anti-nag roster** (approved 2026-07-12, replaces the drafted surface-≤2×-then-park rule): open loops live as a roster in loops.md. The evening brief picks from the roster with rotation — loops surfaced in recent briefs are deprioritized in favor of others, weighted by staleness score, so no single loop nags night after night but nothing is ever hard-parked. No fixed surface cap. "drop it" in chat = mute entry (an explicit user mute is the only thing that removes a loop from rotation).

### 1.4 Dispatcher (v1 — visible terminals)
Flow: chat idea → new `dispatch_task` action (confirm-strip, same autonomy pattern as B2's locked `schedule_task`) → prompt assembly (ramble + project .md + journal lines + his rules baked in: plan-first, no scaffold) → spawn visible iTerm2 window (port Kai 2.0 iTerm integration) running `claude` in project dir, `--permission-mode plan` for builds → registry entry → watcher (session state + JSONL transcript mtime polling) detects waiting-for-input / complete / dead → notifications. **Verification gate: Kai never marks done; user says "vyoma done"/"trash it" in chat**, updating registry + project file.
Safety: allowlist of project dirs — **hard deny anything work (`~/Intern Projects/Blue Ocean`, EEN)**; never `--dangerously-skip-permissions`; max 2 concurrent dispatches. v2 (August): headless `claude -p`/Agent SDK, clarifications mediated via panel.

### 1.5 Hands
Port Spotify/audio/iTerm from Kai 2.0 into `actions.py` registry; per-action auto-approve flags; one-time memory-DB migration into `~/brain/memories/`; archive Kai 2.0.

### 1.6 Day planning
Resume the frozen B2 brainstorm exactly where it stopped (decisions locked — see BUILD_PLAN.md; was mid-presentation of Section 1 data flow). Brief may *propose* tonight's plan through B2's action.

### 1.7 Models / provider / cost (decision 2026-07-12: no personal-key spend)
- Her mind = **existing work Anthropic key for now** (user's call, overriding the drafted personal-key plan). Known gateway quirks stay live while it's primary: tool-injection can hijack `save_fact`/`add_task` (don't trust chat writes landed in ~/brain without checking the file), literal-text caching, and the key **dies 2026-07-31**.
- **Phase 0 therefore = free-provider fallback readiness, not a key purchase**: configure + canary-test Gemini and/or NVIDIA NIM (`OPENAI_COMPAT_BASE_URL`) in the existing `ProviderChain`, set `GEMINI_MODEL_*`/`OPENAI_COMPAT_MODEL_*` env vars, prove the swap is a `.env` `PROVIDER_ORDER` edit. Hard deadline: working fallback before Jul 31.
- Tiering intent unchanged (cheap ambient tier for brief/distill, smart tier for tool-calling chat); concrete models come from whichever provider is active. On the work key: Sonnet 5 chat / Haiku 4.5 ambient as before.
- Dispatched heavy work = Claude Code subscription quota, $0 marginal.
- Est. **~$0/month for now** (work key, then free providers). If the user later opts into a personal Anthropic key, restore the drafted plan: Sonnet 5 chat + Haiku 4.5 ambient, hard monthly cap in config → over cap = ambient-only mode + she says so.

## Part 2 — Build phases (subagent-driven, RAM gate <100MB idle each phase)

| Ph | What | Nights | User input |
|---|---|---|---|
| 0 | Free-provider fallback readiness: Gemini / NVIDIA NIM adapters configured + canary-tested (no injection/caching), model env vars set, swap proven as a `PROVIDER_ORDER` .env edit; gateway-quirk docs stay open until the work key is retired (by Jul 31) | 1 | Get free Gemini and/or NIM key (~10 min), paste into .env himself |
| 1 | persona.md; heartbeat tick engine from digest.py; `noticer.py` scoring; brief + notification + panel strip; loops.md + roster rotation/mute | 2-3 | 30-min persona session; brief window; react to ~3 briefs over a week (threshold tuning IS the deliverable) |
| 2 | Distill→journal rewrite (gateway garbage persists until the work key is swapped out — validate output shape per distill.py's bullet-line filter pattern); episodic retrieval into `context_pack.py`; Kai 2.0 DB migration; disagree-citing-journal persona wiring | 2-3 | Approve journal format; a week of casual chat; 1 smoke ("what did I tell you Tuesday?") |
| 3 | `dispatch.py` + dispatch_task action + prompt assembly + iTerm spawn + registry + watcher + notifications + verification gate + allowlist | 3-4 | Approve allowlist; 3 live dispatches (trivial / real Vyoma-sized / deliberately abandoned); answer terminal clarifications |
| 4 | Hands port into actions.py; auto-approve flags; archive Kai 2.0 | 1-2 | Smoke each action; pick auto-approves |
| 5 | Resume B2 (locked decisions), implement, wire brief→plan proposal | 2 | Remaining B2 design approvals + smoke |
| 6 | August: voice, dispatch v2, polish — parked in future_plans.md | — | — |

Sequencing: Ph1 she speaks first; Ph2 she remembers; Ph3 she acts. Each phase independently shippable. Total user time ≈ 2-3 hrs decisions/tuning over ~4 weeks of normal nights; no fixed schedule required (he rejects routine).

Verification: existing test suite stays green (145+); RAM gate in docs/RAM_GATE.md per convention; per-phase live smoke checklist — **bundle B1's still-unrun smoke checklist with Phase 1's**.
