import XCTest
@testable import MeetingRoomCore

final class OpeningStub: Engine, @unchecked Sendable {
    var opened = Opening.none
    var throwing = false
    var calls: [String] = []
    var kaiNote = "Killed."
    func list() async throws -> [Manager] { [Manager(project: "vault-logic", band: "stale")] }
    func say(_ p: String, _ t: String) async throws -> SayReply { SayReply(project: p, text: "") }
    func broadcast(_ t: String) async throws -> BroadcastReply { BroadcastReply(answers: [:]) }
    func kai(_ t: String) async throws -> KaiReply { calls.append("kai:\(t)"); return KaiReply(picked: [], answers: [:], ranked: [], note: kaiNote) }
    func green(_ p: String, _ w: String) async throws -> String { "" }
    func ack() async throws { calls.append("ack") }
    func stopBuild(_ p: String) async throws -> String { "" }
    struct Boom: Error {}
    func opening() async throws -> Opening { calls.append("opening"); if throwing { throw Boom() }; return opened }
}

@MainActor
final class OpeningTests: XCTestCase {
    static let json = """
    {"show":true,"variant":"weekday-evening","text":"Evening, Suprasidh.\\nTonight:\\n1. deck: a test is waiting on you. 10 min: flip the toggle.",
     "picks":[{"project":"deck","reason":"a test is waiting on you","step":"flip the toggle","test":true,"why":"test","score":495.7}],
     "stale":"vault-logic","choices":["Revive","Park","Done","Kill"],"inbox_count":1,"passed":[],
     "inbox":[{"id":"i1","project":"deck","kind":"decide","size":"big","question":"Merge?","default":null,"deadline":null,
               "buttons":[{"key":"A","label":"merge","default":false}],"free_text":false,"later":true}]}
    """

    func testDecodesOpening() throws {
        let o = try JSONDecoder().decode(Opening.self, from: Data(Self.json.utf8))
        XCTAssertTrue(o.show)
        XCTAssertTrue(o.text.hasPrefix("Evening, Suprasidh."))
        XCTAssertEqual(o.choices, ["Revive", "Park", "Done", "Kill"])
        XCTAssertEqual(o.picks, [OpeningPick(project: "deck", reason: "a test is waiting on you", step: "flip the toggle")])
        XCTAssertEqual(o.stale, "vault-logic")
        XCTAssertEqual(o.inbox.map(\.id), ["i1"])
    }

    func testDecodesAlreadyShownAndMissingFields() throws {
        let a = try JSONDecoder().decode(Opening.self, from: Data(#"{"show":false,"text":"","picks":[],"choices":[]}"#.utf8))
        XCTAssertEqual(a, Opening.none)
        let b = try JSONDecoder().decode(Opening.self, from: Data(#"{"show":true,"text":"hi"}"#.utf8))
        XCTAssertEqual(b.choices, []); XCTAssertEqual(b.inbox, [])
    }

    func testCommandArgs() {
        XCTAssertEqual(ProcessEngine.openingArgs, ["kai", "opening", "--json"])
    }

    func testLaunchShowsCardAsFirstMessageWithButtons() async throws {
        let e = OpeningStub()
        e.opened = try JSONDecoder().decode(Opening.self, from: Data(Self.json.utf8))
        let vm = RoomViewModel(engine: e)
        await vm.appLaunched()
        XCTAssertEqual(vm.thread.count, 1)
        let m = vm.thread[0]
        XCTAssertEqual(m.speaker, .kai)
        XCTAssertEqual(m.choices, ["Revive", "Park", "Done", "Kill"])
        XCTAssertTrue(m.text.contains("Tonight:"))
        XCTAssertEqual(vm.newestChoicesID, m.id)
        XCTAssertEqual(vm.inboxCards.map(\.id), ["i1"])  // her existing cards show with the opening
    }

    func testAlreadyShownAddsNothing() async {
        let e = OpeningStub()
        let vm = RoomViewModel(engine: e)
        await vm.appLaunched()
        await vm.appBecameActive()
        XCTAssertTrue(vm.thread.isEmpty)
        XCTAssertEqual(e.calls.filter { $0 == "opening" }.count, 2)
    }

    func testFailureShowsNothingAndNoError() async {
        let e = OpeningStub(); e.throwing = true
        let vm = RoomViewModel(engine: e)
        await vm.appLaunched()
        XCTAssertTrue(vm.thread.isEmpty)
        XCTAssertNil(vm.error)
    }

    func testButtonSendsTheWordToKai() async throws {
        let e = OpeningStub()
        e.opened = try JSONDecoder().decode(Opening.self, from: Data(Self.json.utf8))
        let vm = RoomViewModel(engine: e)
        await vm.appLaunched()
        await vm.quickReply("Kill")
        XCTAssertTrue(e.calls.contains("kai:Kill"))
        XCTAssertEqual(vm.thread.map(\.speaker), [.kai, .you, .kai])
        XCTAssertEqual(vm.thread.last?.text, "Killed.")
        XCTAssertNil(vm.newestChoicesID)  // the buttons are spent once he answers
    }
}
