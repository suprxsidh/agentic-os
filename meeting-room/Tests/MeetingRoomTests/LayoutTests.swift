import AppKit
import SwiftUI
import XCTest
@testable import MeetingRoomCore

/// Stub engine: fixed managers and cards.
final class LayoutStub: Engine, @unchecked Sendable {
    var managers: [Manager] = []
    var cards: [InboxCard] = []
    func list() async throws -> [Manager] { managers }
    func say(_ p: String, _ t: String) async throws -> SayReply { SayReply(project: p, text: "") }
    func broadcast(_ t: String) async throws -> BroadcastReply { BroadcastReply(answers: [:]) }
    func kai(_ t: String) async throws -> KaiReply { KaiReply(picked: [], answers: [:], ranked: [], note: "") }
    func green(_ p: String, _ w: String) async throws -> String { "" }
    func ack() async throws {}
    func stopBuild(_ p: String) async throws -> String { "" }
    func inboxList() async throws -> [InboxCard] { cards }
}

final class FrameStore: @unchecked Sendable { var frames: [String: CGRect] = [:] }

@MainActor
final class LayoutTests: XCTestCase {
    static let outDir = "/private/tmp/claude-502/-Users-Suprasidh-opencode-projects-stuff/430768b0-2274-4a2e-a480-d33d3f550cc4/scratchpad/shots-layout"

    static func cards() -> [InboxCard] {
        [InboxCard(id: "c1", project: "nebula", kind: "doubt", size: "small", question: "Name the beta: Aurora or Borealis?",
                   deadline: "2026-11-13T20:30:00", buttons: [InboxButton(key: "A", label: "Aurora", isDefault: true), InboxButton(key: "B", label: "Borealis")]),
         InboxCard(id: "c2", project: "ghost-town", kind: "approve", size: "big",
                   question: "ghost-town: 34 unpushed commits. Suggest pushing them to the private remote now. Do it?",
                   buttons: [InboxButton(key: "A", label: "push", isDefault: true), InboxButton(key: "B", label: "keep local")]),
         InboxCard(id: "c3", project: "the-legend-of", kind: "approve", size: "big", question: "the-legend-of: 29 unpushed commits. Push?",
                   deadline: "2026-11-12T22:00:00", buttons: [InboxButton(key: "A", label: "push", isDefault: true), InboxButton(key: "B", label: "keep local")])]
    }

    static func managers() -> [Manager] {
        [Manager(project: "agentic-os", character: "🤖", ask: "I need a decision on the long-term storage layout for the inbox files before I can continue"),
         Manager(project: "ghost-town", character: "👻", ask: "Which of the three map engines should I wire into the renderer this week, and should I drop the legacy one"),
         Manager(project: "nebula", character: "🌌", ask: "Name the beta"),
         Manager(project: "paperplane", character: "✈️", ask: "Ship the landing page copy as written or send it back to the writer for another pass"),
         Manager(project: "vyoma", character: "🪐", ask: "Pick a pricing page", deadlines: ["2026-11-13 pricing page"])]
    }

    func makeVM(cards: [InboxCard], managers: [Manager]) async -> RoomViewModel {
        let e = LayoutStub(); e.cards = cards; e.managers = managers
        let vm = RoomViewModel(engine: e)
        await vm.refresh()
        await vm.loadInbox()
        return vm
    }

    /// Lay the view out in an off-screen window and read the probed frames. Needs no permission.
    func render<V: View>(_ view: V, width: CGFloat, height: CGFloat, png: String) -> [String: CGRect] {
        let store = FrameStore()
        let root = view.onPreferenceChange(ProbeKey.self) { store.frames = $0 }.frame(width: width, height: height)
        let host = NSHostingView(rootView: root)
        host.frame = NSRect(x: 0, y: 0, width: width, height: height)
        let win = NSWindow(contentRect: host.frame, styleMask: [.borderless], backing: .buffered, defer: false)
        win.contentView = host
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.4))
        host.layoutSubtreeIfNeeded()
        try? FileManager.default.createDirectory(atPath: Self.outDir, withIntermediateDirectories: true)
        if let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) {
            host.cacheDisplay(in: host.bounds, to: rep)
            try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: "\(Self.outDir)/\(png).png"))
        }
        return store.frames
    }

    func testThreeCardsShowOneAndFoldTwo() async throws {
        let vm = await makeVM(cards: Self.cards(), managers: Self.managers())
        let f = render(RoomView(vm: vm), width: 860, height: 700, png: "room-3cards-860x700")
        let cardKeys = f.keys.filter { $0.hasPrefix("card.") }
        XCTAssertEqual(cardKeys.count, 1, "frames: \(f.keys.sorted())")
        XCTAssertEqual(cardKeys.first, "card.c3", "big with a deadline leads")
        XCTAssertNotNil(f["moreLine"])
        let thread = try XCTUnwrap(f["thread"]), convo = try XCTUnwrap(f["conversation"])
        XCTAssertGreaterThanOrEqual(convo.height, thread.height * 0.6 - 1, "thread keeps 60% of its panel")
        XCTAssertLessThanOrEqual(f["moreLine"]!.maxY, thread.maxY)
        for (k, r) in f where k.hasPrefix("card.") { XCTAssertGreaterThanOrEqual(r.minX, thread.minX); XCTAssertLessThanOrEqual(r.maxX, thread.maxX); XCTAssertLessThanOrEqual(r.maxY, thread.maxY) }
    }

    func testFoldLineTextAndExpand() {
        let c = Self.cards()
        let folded = InboxCardsView.plan(c, expanded: false)
        XCTAssertEqual(folded.shown.count, 1)
        XCTAssertEqual(folded.line, "+2 more waiting")
        let open = InboxCardsView.plan(c, expanded: true)
        XCTAssertEqual(open.shown.count, 3)
        XCTAssertEqual(open.line, "show less")
        let one = InboxCardsView.plan([c[0]], expanded: false)
        XCTAssertEqual(one.shown.count, 1)
        XCTAssertNil(one.line)
        XCTAssertTrue(InboxCardsView.plan([], expanded: false).shown.isEmpty)
    }

    func testLongChipsStayInsideAtMinimumWidth() async throws {
        let vm = await makeVM(cards: [], managers: Self.managers())
        let f = render(RoomView(vm: vm), width: 860, height: 700, png: "room-chips-860x700")
        let chips = f.filter { $0.key.hasPrefix("chip.") }
        XCTAssertGreaterThanOrEqual(chips.count, 5, "frames: \(f.keys.sorted())")
        for (k, r) in chips {
            XCTAssertGreaterThanOrEqual(r.minX, 0, k)
            XCTAssertLessThanOrEqual(r.maxX, 860 - 16 + 0.5, "\(k) clipped on the right: \(r)")
        }
        XCTAssertGreaterThan(Set(chips.values.map { $0.minY.rounded() }).count, 1, "chips wrap to a second line")
    }

    func testChipsWrapInNarrowWidth() async throws {
        let vm = await makeVM(cards: [], managers: Self.managers())
        let f = render(AskStrip(vm: vm).padding(.horizontal, 16), width: 420, height: 300, png: "chips-420-narrow")
        let chips = f.filter { $0.key.hasPrefix("chip.") }
        XCTAssertGreaterThanOrEqual(chips.count, 5)
        for (k, r) in chips { XCTAssertLessThanOrEqual(r.maxX, 420 - 16 + 0.5, "\(k) clipped: \(r)") }
    }
}
