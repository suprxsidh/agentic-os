import XCTest
@testable import MeetingRoomCore

final class StubEngine: Engine, @unchecked Sendable {
    var managers: [Manager]
    var calls: [String] = []
    var kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "")
    init(_ m: [Manager]) { managers = m }
    func list() async throws -> [Manager] { managers }
    func say(_ p: String, _ t: String) async throws -> SayReply { calls.append("say:\(p):\(t)"); return SayReply(project: p, text: "ok \(p)") }
    func broadcast(_ t: String) async throws -> [String: String] {
        calls.append("broadcast:\(t)")
        return Dictionary(uniqueKeysWithValues: managers.prefix(6).map { ($0.project, "hi") })
    }
    func kai(_ t: String) async throws -> KaiReply { calls.append("kai:\(t)"); return kaiReply }
    func green(_ p: String, _ w: String) async throws -> String { calls.append("green:\(p):\(w)"); return "done" }
}

@MainActor
final class ViewModelTests: XCTestCase {
    func make(_ n: Int = 10) -> (RoomViewModel, StubEngine) {
        let e = StubEngine((0..<n).map { Manager(project: "p\($0)") })
        return (RoomViewModel(engine: e), e)
    }

    func testSeatCapIsSix() async {
        let (vm, _) = make(12); await vm.refresh()
        vm.seat((0..<12).map { "p\($0)" })
        XCTAssertEqual(vm.seatedNames.count, 6)
        vm.seat(["p11"])
        XCTAssertEqual(vm.seatedNames.count, 6)
        XCTAssertEqual(vm.seatedNames.first, "p11")
    }

}
