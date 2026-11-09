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
