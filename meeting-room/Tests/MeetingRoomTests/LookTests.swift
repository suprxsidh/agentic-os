import XCTest
@testable import MeetingRoomCore

final class LookTests: XCTestCase {
    func testAuroraClockTruthTable() {
        XCTAssertTrue(AuroraClock.shouldAnimate(isActive: true, reduceMotion: false))
        XCTAssertFalse(AuroraClock.shouldAnimate(isActive: true, reduceMotion: true))
        XCTAssertFalse(AuroraClock.shouldAnimate(isActive: false, reduceMotion: false))
        XCTAssertFalse(AuroraClock.shouldAnimate(isActive: false, reduceMotion: true))
    }

    func testGrainTileSize() throws {
        let img = try XCTUnwrap(GrainTile.make())
        XCTAssertEqual(img.width, 128)
        XCTAssertEqual(img.height, 128)
    }

    func testDemoList() async throws {
        let m = try await DemoEngine().list()
        XCTAssertEqual(m.count, 8)
        XCTAssertEqual(m.filter(\.isAsking).count, 1)
        XCTAssertEqual(m.filter(\.isStale).count, 1)
        XCTAssertEqual(m.filter { $0.build?.status == "running" }.count, 1)
        XCTAssertEqual(m.filter { $0.build?.status == "finished" }.count, 1)
        XCTAssertEqual(m.first { $0.build?.status == "running" }?.build?.id, "demo0001")
    }

    func testDemoSayLength() async throws {
        let r = try await DemoEngine().say("nebula", "x")
        XCTAssertEqual(r.text.count, 600)
    }

    func testDemoKai() async throws {
        let r = try await DemoEngine().kai("x")
        XCTAssertFalse(r.note.isEmpty)
        XCTAssertEqual(r.answers.count, 2)
        XCTAssertEqual(r.ranked.count, 2)
        XCTAssertEqual(r.actions.filter { !$0.ok }.count, 1)
    }
}
