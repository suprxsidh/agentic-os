import XCTest
@testable import MeetingRoomCore

final class InboxStub: Engine, @unchecked Sendable {
    var cards: [InboxCard] = []
    var reply = InboxReply(ok: true, status: "answered", message: "Done. Using A.")
    var calls: [String] = []
    func list() async throws -> [Manager] { [] }
    func say(_ p: String, _ t: String) async throws -> SayReply { SayReply(project: p, text: "") }
    func broadcast(_ t: String) async throws -> BroadcastReply { BroadcastReply(answers: [:]) }
    func kai(_ t: String) async throws -> KaiReply { KaiReply(picked: [], answers: [:], ranked: [], note: "") }
    func green(_ p: String, _ w: String) async throws -> String { "" }
    func ack() async throws {}
    func stopBuild(_ p: String) async throws -> String { "" }
    func inboxList() async throws -> [InboxCard] { cards }
    func inboxAnswer(_ id: String, _ c: String) async throws -> InboxReply { calls.append("answer:\(id):\(c)"); return reply }
    func inboxLater(_ id: String) async throws -> InboxReply { calls.append("later:\(id)"); return reply }
}

@MainActor
final class InboxTests: XCTestCase {
    static let json = """
    [{"id":"i1","project":"nebula","kind":"decision","size":"S","question":"Name the beta?",
      "default":"A","deadline":"2026-11-15","run":null,
      "buttons":[{"key":"A","label":"Aurora","default":true},{"key":"B","label":"Borealis","default":false}],
      "free_text":false,"later":true}]
    """

    func testDecodesRenderCard() throws {
        let cards = try JSONDecoder().decode([InboxCard].self, from: Data(Self.json.utf8))
        XCTAssertEqual(cards.count, 1)
        XCTAssertEqual(cards[0].project, "nebula")
        XCTAssertEqual(cards[0].defaultKey, "A")
        XCTAssertEqual(cards[0].deadline, "2026-11-15")
        XCTAssertEqual(cards[0].buttons.map(\.key), ["A", "B"])
        XCTAssertTrue(cards[0].buttons[0].isDefault)
        XCTAssertFalse(cards[0].buttons[1].isDefault)
    }

    func testDecodesNullDefaultAndDeadline() throws {
        let j = #"[{"id":"i2","project":"p","kind":"doubt","size":"M","question":"?","default":null,"deadline":null,"buttons":[],"free_text":true,"later":true}]"#
        let c = try JSONDecoder().decode([InboxCard].self, from: Data(j.utf8))
        XCTAssertNil(c[0].defaultKey); XCTAssertNil(c[0].deadline); XCTAssertTrue(c[0].freeText)
    }

    func testReplyDecodes() throws {
        let r = try JSONDecoder().decode(InboxReply.self, from: Data(#"{"ok":true,"status":"answered","message":"Got it."}"#.utf8))
        XCTAssertEqual(r, InboxReply(ok: true, status: "answered", message: "Got it."))
    }

    func testCliArgs() {
        XCTAssertEqual(ProcessEngine.inboxListArgs, ["inbox", "list", "--json"])
        XCTAssertEqual(ProcessEngine.inboxAnswerArgs("i1", "A"), ["inbox", "answer", "--via", "room", "--", "i1", "A"])
        XCTAssertEqual(ProcessEngine.inboxLaterArgs("i1"), ["inbox", "later", "--", "i1"])
    }

    func testEmptyState() async {
        let vm = RoomViewModel(engine: InboxStub())
        await vm.loadInbox()
        XCTAssertTrue(vm.inboxCards.isEmpty)
        XCTAssertTrue(vm.thread.isEmpty)
    }

    func testAnswerShowsKaiLineAndRemovesCard() async throws {
        let e = InboxStub()
        e.cards = try JSONDecoder().decode([InboxCard].self, from: Data(Self.json.utf8))
        let vm = RoomViewModel(engine: e)
        await vm.loadInbox()
        XCTAssertEqual(vm.inboxCards.count, 1)
        await vm.answer(vm.inboxCards[0], "A")
        XCTAssertEqual(e.calls, ["answer:i1:A"])
        XCTAssertTrue(vm.inboxCards.isEmpty)
        XCTAssertEqual(vm.thread.last?.speaker, .kai)
        XCTAssertEqual(vm.thread.last?.text, "Done. Using A.")
    }

    func testLaterRemovesCard() async throws {
        let e = InboxStub()
        e.cards = try JSONDecoder().decode([InboxCard].self, from: Data(Self.json.utf8))
        e.reply = InboxReply(ok: true, status: "later", message: "I will ask again.")
        let vm = RoomViewModel(engine: e)
        await vm.loadInbox()
        await vm.later(vm.inboxCards[0])
        XCTAssertEqual(e.calls, ["later:i1"])
        XCTAssertTrue(vm.inboxCards.isEmpty)
        XCTAssertEqual(vm.thread.last?.text, "I will ask again.")
    }

    func testRefusedAnswerKeepsCardFromEngineList() async throws {
        let e = InboxStub()
        e.cards = try JSONDecoder().decode([InboxCard].self, from: Data(Self.json.utf8))
        e.reply = InboxReply(ok: false, status: "error", message: "Not now.")
        let vm = RoomViewModel(engine: e)
        await vm.loadInbox()
        await vm.answer(vm.inboxCards[0], "B")
        XCTAssertEqual(vm.inboxCards.count, 1)
        XCTAssertEqual(vm.thread.last?.text, "Not now.")
    }
}
