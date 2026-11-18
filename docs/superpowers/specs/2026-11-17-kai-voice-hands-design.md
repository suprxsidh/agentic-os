# Kai voice hands: design (v2, 2026-11-17)

**Answer:** Fn hold records. Apple's on-device speech model writes the text. `agentic hands` asks one model for a short list of steps. Kai runs fixed scripts and posts a notification. Nothing new stays in memory between commands.

## Spec card

| Field | Value |
|---|---|
| Trigger | Fn hold (dictation agent); paste mode stays one setting away (`FN_TARGET=paste`) |
| STT (speech to text) | Apple SpeechAnalyzer, on-device; replaces Gemini and the copied work key |
| Brain | `agentic hands "<text>"`, one model call, returns up to 5 steps |
| Model swap | `PROVIDER_ORDER` in `~/agentic-os/.env`; tiers `HANDS_FAST` (Haiku) and `HANDS_SMART` (Sonnet) |
| Hands | fixed scripts, no screen clicking; browser code sits behind one adapter |
| Ack | `terminal-notifier` banner: "Heard: <text>. Did: <steps>" |
| Idle RAM added | 0 MB in Kai; Swift agent not yet measured |
| Latency | about 4 to 5 s from Fn release (agent-measured: model call about 3.3 s) |

## Audit

Keep HotkeyMonitor, AudioRecorder, NoiseGate, TextInjector, `open_app`, `wezterm_launch`. Replace GeminiClient (work key, network trip). Turn off brainstorm triple-tap in Kai mode. Leave out `room_router`, `iterm.py`, `legacy_kai2_voice` (heavy or unused).

## Data flow

1. Fn hold records. NoiseGate drops silent clips.
2. SpeechTranscriber writes text. Hints carry app, Space and playlist names.
3. The Swift agent runs `agentic hands "<text>"` and does not wait.
4. `hands.py` sends one prompt: tool list, app names, Arc Spaces and Top Apps, playlist aliases, project names.
5. The model returns `{"steps":[{"tool","args"}], "say"}`. Code checks it. No keyword routing.
6. Steps run in order. A step that needs an app waits up to 15 s for it.
7. The banner shows what Kai heard and did, or the error.

## Model tiers

Haiku picks first. Kai retries once on Sonnet if Haiku returns `none`, bad JSON, or more than 2 steps. A hard command then costs about 3 s more.

## Tools

| Tool | Mechanism |
|---|---|
| `open_app(name)`, `close_app(name)` | `open_app` exists. `close_app` asks the app to quit; never force-quits; refuses Finder and system apps |
| `arc_open(space, item)`; "mail" means the personal Gmail, and Kai asks if unclear | Kai reads Arc's `StorableSidebar.json` fresh each time (it lists 4 Spaces and the Top Apps, Arc's pinned tabs). Then AppleScript `focus` on the Space and a new tab at the item's URL |
| `web_search(query, normal=false)` | Incognito Arc window by default, Google. Normal window only if you say "normal search" |
| `play(query, type)` | `sonora --json play --search <q> --type song/album/artist/playlist` |
| `transport(pause/next/prev/volume)` | `sonora pause`, `next`, `prev`, `volume` |
| `claude_in_wezterm(project, prompt)` | existing `wezterm_launch` |
| `antigravity_open(project)` | `open -a Antigravity <folder>` |
| `none` | banner "Did not catch: <text>" |

### Learned aliases

Your playlist names live in your Spotify account, not in Sonora's local database (0 playlists there). The first time you say "my English playlist", Kai searches playlists named English. Among exact-title hits Kai takes yours, else Spotify's, else a single other one, then saves and plays it; otherwise the banner asks "Save English as <hit>?" and you answer by voice. Kai stores it in `~/brain/kai/hands_aliases.json` and uses it directly after that.

### Questions in flight

Kai holds one open question for 120 s in `~/brain/kai/hands_pending.json`. Your next Fn hold answers it.

### Browser adapter

Arc code lives in one file (`browser_arc.py`). You plan to leave Arc, so a new browser means one new adapter file.

## Sonora CLI (tested 2026-11-17)

Sonora 0.50.1, launched in the background and visible: `current`, `providers` and `search` work. Search for "english" returned your playlist "English" first, with `by: Suprxsidh`. 0.47.0 and hidden launches failed, so Kai launches Sonora visibly and needs version 0.50.1 or later. A playlist hit whose `by` is you can be saved as an alias without asking.

## Failure behaviour

| Failure | Result |
|---|---|
| Empty text | Red dot flash, no model call |
| Bad JSON twice | Banner "Kai could not decide: <text>" |
| Unknown name or script error | Banner naming it, with first stderr line |
| "No, not that" or "undo" right after | Reverses the last step if it can (quit the app Kai opened, pause the song) |

Repeating a command is safe.

## Build blocks

| # | Block | Integration check |
|---|---|---|
| 1 | `hands.py`, CLI, stub model, pending and alias files | `room_scenarios.py` still passes |
| 2 | Tools, including Sonora retest and Arc Space focus | each runs from fixed JSON |
| 3 | Real model call, tiers, banner | 15 spoken-style strings pick the right steps |
| 4 | Swift: SpeechTranscriber replaces Gemini; platform macOS 26 | `swift test` passes; a WAV gives the right text |
| 5 | Swift: `FN_TARGET=kai` runs the CLI | Fn hold gives a banner; `paste` mode still pastes |
| 6 | Measure | idle and recording RSS; Fn release to banner time |

## Test plan (a different agent than the coder runs it)

| Say | Pass when |
|---|---|
| "search the web for swift speech analyzer" | Incognito Arc window shows Google results |
| "open mail" | Personal Gmail opens in the right Space |
| "open sonora, my english playlist, then closer by august moon" | Playlist alias used, that song plays |
| "pause", "next", "volume 40" | Sonora obeys |
| "close sonora" | Sonora quits |
| "open claude in agentic-os and tell it to run the tests" | WezTerm runs `claude` in `~/agentic-os` with that message |
| "open antigravity on dictation-agent" | That folder opens |
| silent hold; nonsense phrase | No action |

## Questions for Suprasidh

None open.

Suggestions (not done): stream the first clause while you speak and run safe steps early; a log of every command in `~/brain/kai/`.

## Sources

- https://dev.to/iravoice/apple-speechanalyzer-vs-whispercpp-a-40-speaker-mac-benchmark-40i4
- https://docs.fluidinference.com/reference/benchmarks.md
- https://wezterm.org/cli/cli/send-text.html
- https://code.claude.com/docs/en/headless.md
- Local: `sdef` on Arc; `sonora --help`; Arc `StorableSidebar.json`
