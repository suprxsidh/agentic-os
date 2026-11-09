# Kai Room Redesign (layout C) Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** Replace the flat brown-oval room with layout C: a glass strip of seats on top, a full-width chat thread below, aurora and grain behind, as in the old Kai panel.

**Spec:** this file. Chosen by Suprasidh on 2026-11-09 from mockups `~/agentic-os/.superpowers/brainstorm/88530-1794217140/content/room-directions-v2.html` (card C). Reason: the old room "looks too plain and flat and doesn't invite collaboration".

**Tech:** Swift 6, SwiftUI, package `meeting-room/` (`swift test`). No Python changes.

## Global constraints

- Branch `kai-room-redesign`, worktree `~/agentic-os-kai-room-redesign`. Stage named files only. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Never run `build-app.sh` (it replaces the app Suprasidh is using). Build with `swift build` and run `.build/debug/KaiMeetingRoom`.
- Never submit real messages or actions against the real brain in tests or checks. Use demo mode (Task 2).
- RAM under 200 MB and idle CPU near 0 when the window is inactive. The aurora redraws at most 12 times a second and stops when the window is not active.
- All reply text is selectable and shown in full. Dark appearance only.
- Keep `Engine`, `RoomLink`, `BuildInfo`, `KaiReply` and the CLI contract unchanged.

## Review focus

| Condition | Expected |
|-----------|----------|
| 600-character reply | Shown in full in the thread, selectable, no popover |
| 60 messages in a row | Thread scrolls to the newest, memory stays flat (cap 200 messages) |
| Window inactive or hidden | Aurora timer stops |
| 42 managers, 6 seated | Strip shows 6 plus a "+36" menu that opens One-on-one |
| Banner click on a manager | That manager selected, thread shows their last replies, cursor in the input |

## Task 1: Thread model in the view model

**Files:** modify `Sources/MeetingRoom/RoomViewModel.swift`, `Models.swift`; test `Tests/MeetingRoomTests/ViewModelTests.swift`.

**Produces:**
```swift
public struct ThreadMessage: Identifiable, Equatable, Sendable {
    public enum Speaker: Equatable, Sendable { case you, kai, manager(String), system }
    public enum Kind: Equatable, Sendable { case say, note, failure, greenLight }
    public let id: Int; public let speaker: Speaker; public let kind: Kind
    public let text: String; public let ranked: [String]   // ranked only for .greenLight
}
@Published public private(set) var thread: [ThreadMessage]   // cap 200, oldest dropped
static let threadCap = 200
```

- [ ] Failing tests: `.kai` submit appends `.you` say, then `.kai` note (if note non-empty), one `.failure` per failed action (`"✗ <project>: <message>"`), one `.manager(p)` say per answer in `ranked` order, then one `.greenLight` message with `ranked` when `ranked` is non-empty. `.everyone` appends `.you` then managers sorted by name. `.oneOnOne` appends `.you` then `.manager(p)`. 205 submits leave exactly 200 messages and ids stay unique and increasing. The default `mode` is `.kai`. Existing tests that assume `.everyone` are updated, not weakened.
- [ ] Run `swift test`: FAIL. Implement. Keep `bubbles`, `ranked`, `kaiNote`, `kaiActions`, `greenResults` as they are. Run: PASS. Commit.

## Task 2: Look primitives and demo mode

**Files:** create `Sources/MeetingRoom/Theme.swift`, `AuroraBackground.swift`, `GrainOverlay.swift`, `Sources/App/DemoEngine.swift`; modify `Sources/App/main.swift`; tests for the pure parts.

**Produces:**
```swift
struct GlassCard: ViewModifier        // .glass(radius: 14) on any View
struct AuroraBackground: View         // black base, 3 blurred drifting radial gradients (teal, violet, rose)
enum AuroraClock { static func shouldAnimate(isActive: Bool, reduceMotion: Bool) -> Bool }
struct GrainOverlay: View             // static noise tile, opacity 0.05, no hit testing
public struct DemoEngine: Engine      // canned managers, replies (one 600-char), a running build, asks
```

- [ ] Failing tests: `AuroraClock.shouldAnimate(isActive: false, reduceMotion: false) == false`; true only when active and not reduce-motion. `DemoEngine().list()` returns 8 managers including one asking, one stale, one with a `running` build. `DemoEngine().kai(...)` returns a note, 2 answers, and `ranked` of 2.
- [ ] Implement. `AuroraBackground` uses `TimelineView(.animation(minimumInterval: 1.0/12.0, paused: !shouldAnimate))` and `Canvas`. Palette from the old panel: base `#010103`, teal `(80,200,170)`, violet `(120,110,255)`, rose `(255,120,170)` at 0.35-0.55 alpha. `GlassCard`: dark tint `rgba(8,9,16,0.42)` over `.ultraThinMaterial`, 1 px white 0.09 stroke. `main.swift` uses `DemoEngine` when env `KAI_ROOM_DEMO=1`. `swift test`, commit.

## Task 3: Layout C views

**Files:** create `Sources/MeetingRoom/SeatStrip.swift`, `ThreadView.swift`, `MessageRow.swift`; modify `RoomView.swift`, `InputBar.swift`, `AskStrip.swift`; delete `TableView.swift`, `RankedView.swift`.

- [ ] Implement per Spec card C. `RoomView`: ZStack of `AuroraBackground`, `GrainOverlay`, then VStack of `AskStrip` (glass chips), `SeatStrip`, `ThreadView`, `InputBar`; `.preferredColorScheme(.dark)`, min size 860x640. `SeatStrip`: Kai avatar (🪄, larger) then seated managers as chips (emoji 28pt, name, status dot: orange asking, green build running, grey stale, none otherwise; thin progress line under a running build; accent ring when selected); click = `vm.talkTo`; a "+N" `Menu` lists unseated managers. `ThreadView`: `ScrollViewReader`, `LazyVStack`; you right-aligned accent bubble; Kai and managers left with avatar and name; `.failure` red-tinted chip; `.greenLight` row with Yes and Stop buttons per ranked project using `vm.green` and `vm.greenResults`; in One-on-one the selected manager's `BuildInfo` shows as a chip with Stop or Dismiss (reuse logic from `BuildStrip`, keep `vm.stopping`). Auto-scroll to the newest on change. `InputBar`: glass container, segmented mode picker, manager picker when One-on-one, field, Send; focus on `focusTick`. Empty thread: a hint "Ask Kai, or click a seat to talk to a manager."
- [ ] `swift test` passes; `swift build` passes. Commit.

## Task 4: Live visual check (controller, not a subagent)

- [ ] Run `KAI_ROOM_DEMO=1 .build/debug/KaiMeetingRoom`; capture only its window; check RAM (`ps -o rss`) and CPU for 10 s active and inactive; fix layout issues through one fix dispatch.
