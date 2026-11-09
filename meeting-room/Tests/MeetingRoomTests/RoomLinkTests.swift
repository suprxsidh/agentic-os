import XCTest
@testable import MeetingRoomCore

@MainActor
final class RoomLinkTests: XCTestCase {
    func testParse() {
        XCTAssertEqual(RoomLink.parse("kairoom://boardom"), .project("boardom"))
        XCTAssertEqual(RoomLink.parse("kairoom://Board%20Room"), .project("Board Room"))
        XCTAssertEqual(RoomLink.parse("KAIROOM://Boardom/x"), .project("Boardom"))
        XCTAssertEqual(RoomLink.parse("kairoom://room"), .room)
        XCTAssertNil(RoomLink.parse("http://x"))
        XCTAssertNil(RoomLink.parse("kairoom://"))
    }

    func testOpenProject() async {
        let e = StubEngine([Manager(project: "boardom"), Manager(project: "p1")])
        let vm = RoomViewModel(engine: e)
        let before = vm.focusTick
        await vm.open(.project("boardom"))
        XCTAssertEqual(vm.mode, .oneOnOne)
        XCTAssertEqual(vm.oneOnOneProject, "boardom")
        XCTAssertEqual(e.calls.filter { $0 == "ack" }.count, 1)
        XCTAssertEqual(vm.focusTick, before + 1)
    }
}

final class SlowListEngine: Engine, @unchecked Sendable {
    let inner: StubEngine
    var delay: UInt64 = 0
    init(_ i: StubEngine) { inner = i }
    func list() async throws -> [Manager] {
        let d = delay
        if d > 0 { try await Task.sleep(nanoseconds: d) }
        return try await inner.list()
    }
    func say(_ p: String, _ t: String) async throws -> SayReply { try await inner.say(p, t) }
    func broadcast(_ t: String) async throws -> [String: String] { try await inner.broadcast(t) }
    func kai(_ t: String) async throws -> KaiReply { try await inner.kai(t) }
    func green(_ p: String, _ w: String) async throws -> String { try await inner.green(p, w) }
    func ack() async throws { try await inner.ack() }
    func stopBuild(_ p: String) async throws -> String { try await inner.stopBuild(p) }
}

@MainActor
final class RoomLinkRaceTests: XCTestCase {
    func testSlowRefreshAfterOpenKeepsSeat() async {
        let stub = StubEngine((0..<10).map { Manager(project: "p\($0)") } + [Manager(project: "boardom")])
        let e = SlowListEngine(stub)
        let vm = RoomViewModel(engine: e)
        await vm.refresh()
        e.delay = 300_000_000
        let slow = Task { await vm.refresh() }
        try? await Task.sleep(nanoseconds: 50_000_000)
        e.delay = 0
        await vm.open(.project("boardom"))
        await slow.value
        XCTAssertTrue(vm.seatedNames.contains("boardom"))
        XCTAssertEqual(vm.mode, .oneOnOne)
        XCTAssertEqual(vm.oneOnOneProject, "boardom")
    }

    func testUnknownProjectShowsErrorAndKeepsMode() async {
        let stub = StubEngine([Manager(project: "p1")])
        let vm = RoomViewModel(engine: stub)
        vm.mode = .everyone
        await vm.open(.project("nope"))
        XCTAssertEqual(vm.error, "Unknown manager: nope")
        XCTAssertEqual(vm.mode, .everyone)
        XCTAssertNil(vm.oneOnOneProject)
        XCTAssertEqual(stub.calls.filter { $0 == "ack" }.count, 1)
    }
}
