import XCTest
@testable import MeetingRoomCore

final class DeadlineTests: XCTestCase {
    let cal: Calendar = { var c = Calendar(identifier: .gregorian); c.timeZone = TimeZone(identifier: "Europe/London")!; return c }()
    let loc = Locale(identifier: "en_GB")
    /// Thursday 2026-11-12 14:00 local.
    var now: Date { cal.date(from: DateComponents(year: 2026, month: 11, day: 12, hour: 14))! }

    func f(_ s: String?) -> String { Deadline.friendly(s, now: now, calendar: cal, locale: loc) }

    func testFriendly() {
        XCTAssertEqual(f("2026-11-12T20:30:00"), "tonight 20:30")
        XCTAssertEqual(f("2026-11-12T16:00:00"), "today 16:00")
        XCTAssertEqual(f("2026-11-13T09:00:00"), "tomorrow 09:00")
        XCTAssertEqual(f("2026-11-15T22:00:00"), "Sun 22:00")
        XCTAssertEqual(f("2026-11-12T10:00:00"), "overdue")
        XCTAssertEqual(f("2026-11-10"), "overdue")
        XCTAssertEqual(f("2026-11-13"), "tomorrow")
        XCTAssertEqual(f("2026-12-03T18:00:00"), "3 Dec 18:00")
    }

    func testNoDeadline() {
        XCTAssertEqual(f(nil), "no rush")
        XCTAssertEqual(f(""), "no rush")
        XCTAssertEqual(f("garbage"), "no rush")
    }

    func testZonedStampShowsLocalTime() {
        XCTAssertEqual(f("2026-11-12T20:30:00Z"), "tonight 20:30")  // London is UTC in November
    }

    func testUsLocale() {
        XCTAssertEqual(Deadline.friendly("2026-11-13T09:00:00", now: now, calendar: cal, locale: Locale(identifier: "en_US")), "tomorrow 9:00\u{202F}AM")
    }

    func testOrderBigFirstThenEarliestDeadline() {
        func c(_ id: String, _ size: String, _ d: String?) -> InboxCard { InboxCard(id: id, project: id, size: size, question: "q", deadline: d) }
        let sorted = InboxOrder.sorted([c("s1", "small", "2026-11-12T18:00:00"), c("b-none", "big", nil),
                                        c("b-late", "big", "2026-11-14T09:00:00"), c("b-soon", "big", "2026-11-12T20:00:00"),
                                        c("s2", "small", nil)], calendar: cal)
        XCTAssertEqual(sorted.map(\.id), ["b-soon", "b-late", "b-none", "s1", "s2"])
    }
}

@MainActor
final class IdleSleepTests: XCTestCase {
    func testAuroraSleepsAfterIdleAndWakesOnPoke() async throws {
        let saved = WindowActivity.idleAfter
        defer { WindowActivity.idleAfter = saved }
        WindowActivity.idleAfter = 0.15
        let a = WindowActivity()
        XCTAssertTrue(a.isRecent)
        a.poke()
        try await Task.sleep(nanoseconds: 450_000_000)
        XCTAssertFalse(a.isRecent, "freezes after the idle time")
        XCTAssertFalse(a.shouldAnimate(reduceMotion: false))
        a.poke()
        XCTAssertTrue(a.isRecent, "a poke wakes it")
    }
}
