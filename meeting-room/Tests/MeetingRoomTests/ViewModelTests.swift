import XCTest
@testable import MeetingRoomCore

final class StubEngine: Engine, @unchecked Sendable {
    var managers: [Manager]
    var calls: [String] = []
    var stopDelay: UInt64 = 0
    var kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "")
    var throwing = false
    /// Non-empty makes say/broadcast/kai reply with this error and the fixed fallback line.
    var replyError = ""
    var greenDelay: UInt64 = 0
    var onCall: (@Sendable () -> Void)?
    init(_ m: [Manager]) { managers = m }
    func list() async throws -> [Manager] { managers }
    struct Boom: Error, LocalizedError { var errorDescription: String? { "boom" } }
    func say(_ p: String, _ t: String) async throws -> SayReply { onCall?(); if throwing { throw Boom() }; calls.append("say:\(p):\(t)"); return SayReply(project: p, text: replyError.isEmpty ? "ok \(p)" : "I cannot answer right now.", error: replyError) }
    func broadcast(_ t: String) async throws -> BroadcastReply {
        onCall?(); if throwing { throw Boom() }
        calls.append("broadcast:\(t)")
        return BroadcastReply(answers: Dictionary(uniqueKeysWithValues: managers.prefix(6).map { ($0.project, replyError.isEmpty ? "hi" : "No answer") }), error: replyError)
    }
    func kai(_ t: String) async throws -> KaiReply {
        onCall?(); if throwing { throw Boom() }; calls.append("kai:\(t)")
        var r = kaiReply
        if !replyError.isEmpty { r = KaiReply(picked: [], answers: [:], ranked: [], note: "I could not route that right now.", error: replyError) }
        return r
    }
    func green(_ p: String, _ w: String) async throws -> String { if greenDelay > 0 { try await Task.sleep(nanoseconds: greenDelay) }; calls.append("green:\(p):\(w)"); return "done" }
    func ack() async throws { calls.append("ack") }
    func stopBuild(_ p: String) async throws -> String { if stopDelay > 0 { try await Task.sleep(nanoseconds: stopDelay) }; calls.append("stopBuild:\(p)"); return "stopped" }
}

@MainActor
final class ViewModelTests: XCTestCase {
    func make(_ n: Int = 10) -> (RoomViewModel, StubEngine) {
        let e = StubEngine((0..<n).map { Manager(project: "p\($0)") })
        return (RoomViewModel(engine: e), e)
    }

    func testLaunchAcks() async {
        let (vm, e) = make(3)
        await vm.appLaunched()
        XCTAssertEqual(e.calls, ["ack"])
        XCTAssertEqual(vm.managers.count, 3)  // and it still loads the list
    }

    func testBecomingActiveAcks() async {
        let (vm, e) = make(3)
        await vm.appBecameActive()
        await vm.appBecameActive()
        XCTAssertEqual(e.calls, ["ack", "ack"])
    }

    func testEveryoneCallsBroadcast() async {
        let (vm, e) = make(); await vm.refresh()
        vm.mode = .everyone; vm.input = "ideas?"
        await vm.submit()
        XCTAssertEqual(e.calls, ["broadcast:ideas?"])
        XCTAssertEqual(vm.bubbles.count, 6)
        XCTAssertEqual(vm.input, "")
    }

    func testKaiSeatsPickedManagers() async {
        let (vm, e) = make(); await vm.refresh()
        e.kaiReply = KaiReply(picked: ["p3", "p7"], answers: ["p3": "a", "p7": "b"], ranked: ["p7", "p3"], note: "n")
        vm.mode = .kai; vm.input = "games?"
        await vm.submit()
        XCTAssertEqual(e.calls, ["kai:games?"])
        XCTAssertTrue(vm.seatedNames.contains("p3") && vm.seatedNames.contains("p7"))
        XCTAssertEqual(vm.ranked, ["p7", "p3"])
        XCTAssertEqual(vm.bubbles["p7"], "b")
    }

    func testQuickReplySendsSameTextAsTyping() async {
        let (vm, e) = make(); await vm.refresh()
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "old: still active?",
                              choices: ["Active", "Stale", "Skip"])
        vm.mode = .kai; vm.input = "go through my projects"
        await vm.submit()
        XCTAssertEqual(vm.thread.last?.choices, ["Active", "Stale", "Skip"])
        XCTAssertNotNil(vm.newestChoicesID)
        vm.mode = .everyone; vm.input = "draft"
        await vm.quickReply("Stale")
        XCTAssertEqual(e.calls.last, "kai:Stale")
        XCTAssertEqual(vm.input, "draft")
        XCTAssertEqual(vm.mode, .everyone)
    }

    func testKaiActionsSetThenClearedByEveryone() async {
        let (vm, e) = make(); await vm.refresh()
        let a = KaiAction(project: "p1", word: "closed", ok: true, message: "")
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "n", actions: [a])
        vm.mode = .kai; vm.input = "close p1"; await vm.submit()
        XCTAssertEqual(vm.kaiActions, [a])
        vm.mode = .everyone; vm.input = "hi"; await vm.submit()
        XCTAssertEqual(vm.kaiActions, [])
    }

    func testOneOnOneSubmitClearsKaiActions() async {
        let (vm, e) = make(); await vm.refresh()
        let a = KaiAction(project: "p1", word: "closed", ok: true, message: "")
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "n", actions: [a])
        vm.mode = .kai; vm.input = "close p1"; await vm.submit()
        XCTAssertEqual(vm.kaiActions, [a])
        vm.talkTo("p8"); vm.input = "status?"; await vm.submit()
        XCTAssertEqual(vm.kaiActions, [])
    }

    func testOnlyFailedActionsAreShown() async {
        let (vm, e) = make(); await vm.refresh()
        let ok = KaiAction(project: "p1", word: "closed", ok: true, message: "")
        let bad = KaiAction(project: "p2", word: "closed", ok: false, message: "gate")
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "n", actions: [ok, bad])
        vm.mode = .kai; vm.input = "close p1 p2"; await vm.submit()
        XCTAssertEqual(vm.failedKaiActions, [bad])
    }

    func testKaiNoPickSeatsNone() async {
        let (vm, e) = make(); await vm.refresh()
        let before = vm.seatedNames
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "nothing fits")
        vm.mode = .kai; vm.input = "x"; await vm.submit()
        XCTAssertEqual(vm.seatedNames, before); XCTAssertEqual(vm.kaiNote, "nothing fits")
    }

    func testOneOnOneCallsSay() async {
        let (vm, e) = make(); await vm.refresh()
        vm.talkTo("p8"); vm.input = "status?"
        await vm.submit()
        XCTAssertEqual(e.calls, ["say:p8:status?"])
        XCTAssertEqual(vm.seatedNames.first, "p8")
        XCTAssertEqual(vm.bubbles["p8"], "ok p8")
    }

    func testSeatCapIsSix() async {
        let (vm, _) = make(12); await vm.refresh()
        vm.seat((0..<12).map { "p\($0)" })
        XCTAssertEqual(vm.seatedNames.count, 6)
        vm.seat(["p11"])
        XCTAssertEqual(vm.seatedNames.count, 6)
        XCTAssertEqual(vm.seatedNames.first, "p11")
    }

    func testGreenCallsEngine() async {
        let (vm, e) = make(); await vm.refresh()
        await vm.green("p1", "yes")
        XCTAssertEqual(e.calls, ["green:p1:yes"]); XCTAssertEqual(vm.greenResults["p1"], "done")
    }

    func testStopBuildCallsEngineAndReloads() async {
        let (vm, e) = make(); await vm.refresh()
        await vm.stopBuild("boardom")
        XCTAssertEqual(e.calls, ["stopBuild:boardom"]); XCTAssertEqual(vm.greenResults["boardom"], "stopped")
    }

    func testStopBuildTwiceConcurrentlyCallsEngineOnce() async {
        let (vm, e) = make(); await vm.refresh()
        e.stopDelay = 200_000_000
        async let a: Void = vm.stopBuild("boardom")
        async let b: Void = vm.stopBuild("boardom")
        _ = await (a, b)
        XCTAssertEqual(e.calls.filter { $0 == "stopBuild:boardom" }.count, 1)
        XCTAssertTrue(vm.stopping.isEmpty)
    }

    func testAskStripOldestFirst() async {
        let e = StubEngine([
            Manager(project: "b", ask: "q", askSince: "2026-11-03"),
            Manager(project: "z", ask: "q", askSince: "2026-11-01"),
            Manager(project: "a", ask: "q", askSince: "2026-11-03"),
            Manager(project: "n", ask: "q"),
            Manager(project: "quiet"),
        ])
        let vm = RoomViewModel(engine: e); await vm.refresh()
        XCTAssertEqual(vm.asking.map(\.project), ["z", "a", "b", "n"])
        XCTAssertEqual(Array(vm.seatedNames.prefix(4)), ["z", "a", "b", "n"])
    }

    func testHardCompletedNeverSeats() async {
        let e = StubEngine([
            Manager(project: "closed-asking", band: "hard_completed", ask: "q", askSince: "2026-11-01", seated: true),
            Manager(project: "closed", band: "hard_completed"),
            Manager(project: "done", band: "completed"),
            Manager(project: "live"),
        ])
        let vm = RoomViewModel(engine: e); await vm.refresh()
        XCTAssertEqual(vm.seatedNames, ["live"])
    }

    // MARK: thread

    func testDefaultModeIsKai() {
        let (vm, _) = make()
        XCTAssertEqual(vm.mode, .kai)
    }

    func testKaiThreadOrder() async {
        let (vm, e) = make(); await vm.refresh()
        let bad = KaiAction(project: "p2", word: "closed", ok: false, message: "gate")
        let ok = KaiAction(project: "p1", word: "closed", ok: true, message: "")
        e.kaiReply = KaiReply(picked: ["p3", "p7"], answers: ["p3": "a", "p7": "b", "p9": "", "p5": "extra"],
                              ranked: ["p7", "p3", "p9"], note: "the note", actions: [ok, bad])
        vm.mode = .kai; vm.input = "  games?  "
        await vm.submit()
        let t = vm.thread
        XCTAssertEqual(t.map(\.speaker), [.you, .kai, .kai, .manager("p7"), .manager("p3"), .manager("p9"), .manager("p5"), .system])
        XCTAssertEqual(t.map(\.kind), [.say, .note, .failure, .say, .say, .say, .say, .greenLight])
        XCTAssertEqual(t[0].text, "games?")
        XCTAssertEqual(t[1].text, "the note")
        XCTAssertEqual(t[2].text, "✗ p2: gate")
        XCTAssertEqual(t[3].text, "b")
        XCTAssertEqual(t[4].text, "a")
        XCTAssertEqual(t[5].text, "…")
        XCTAssertEqual(t[6].text, "extra")
        XCTAssertEqual(t[7].text, "Kai ranked these. Green-light one?")
        XCTAssertEqual(t[7].ranked, ["p7", "p3", "p9"])
        XCTAssertEqual(t[0].ranked, [])
        XCTAssertEqual(vm.input, "")
    }

    func testKaiEmptyNoteNoRankedAddsNoNoteOrGreenLight() async {
        let (vm, e) = make(); await vm.refresh()
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "")
        vm.mode = .kai; vm.input = "x"; await vm.submit()
        XCTAssertEqual(vm.thread.map(\.kind), [.say])
        XCTAssertEqual(vm.thread.first?.speaker, .you)
    }

    func testKaiKeepsFullLongText() async {
        let (vm, e) = make(); await vm.refresh()
        let long = String(repeating: "word ", count: 200)
        e.kaiReply = KaiReply(picked: ["p1"], answers: ["p1": long], ranked: ["p1"], note: long)
        vm.mode = .kai; vm.input = "x"; await vm.submit()
        XCTAssertEqual(vm.thread[1].text, long)
        XCTAssertEqual(vm.thread[2].text, long)
    }

    func testEveryoneThreadSortedByName() async {
        let (vm, _) = make(); await vm.refresh()
        vm.mode = .everyone; vm.input = "ideas?"
        await vm.submit()
        XCTAssertEqual(vm.thread.map(\.speaker),
                       [.you] + (0..<6).map { .manager("p\($0)") })
        XCTAssertTrue(vm.thread.allSatisfy { $0.kind == .say })
        XCTAssertEqual(vm.thread[1].text, "hi")
    }

    func testOneOnOneThread() async {
        let (vm, _) = make(); await vm.refresh()
        vm.talkTo("p8"); vm.input = "status?"
        await vm.submit()
        XCTAssertEqual(vm.thread.map(\.speaker), [.you, .manager("p8")])
        XCTAssertEqual(vm.thread.map(\.text), ["status?", "ok p8"])
    }

    func testFailedSubmitLeavesNoMessage() async {
        let (vm, _) = make()
        vm.mode = .oneOnOne
        vm.input = "hello"
        await vm.submit()
        XCTAssertTrue(vm.thread.isEmpty)
    }

    func testThreadCapAndIds() async {
        let (vm, e) = make(); await vm.refresh()
        e.kaiReply = KaiReply(picked: [], answers: [:], ranked: [], note: "n")
        vm.mode = .kai
        for i in 0..<205 { vm.input = "q\(i)"; await vm.submit() }
        XCTAssertEqual(RoomViewModel.threadCap, 200)
        XCTAssertEqual(vm.thread.count, 200)
        let ids = vm.thread.map(\.id)
        XCTAssertEqual(Set(ids).count, 200)
        XCTAssertEqual(ids, ids.sorted())
        XCTAssertEqual(ids.last, 410)
        XCTAssertEqual(ids.first, 211)
    }

    // MARK: fix wave

    func testThrowingEnginesRemoveYouMessageAndRestoreInput() async {
        for mode in InputMode.allCases {
            let (vm, e) = make(); await vm.refresh()
            e.throwing = true
            vm.mode = mode
            if mode == .oneOnOne { vm.talkTo("p1") }
            vm.input = "hello \(mode.rawValue)"
            await vm.submit()
            XCTAssertTrue(vm.thread.isEmpty, "mode \(mode)")
            XCTAssertEqual(vm.input, "hello \(mode.rawValue)")
            XCTAssertEqual(vm.error, "boom")
            XCTAssertFalse(vm.busy)
        }
    }

    func testYouMessageAppearsBeforeEngineAnswers() async {
        let (vm, e) = make(); await vm.refresh()
        let seen = Seen()
        e.onCall = { [unowned vm] in
            DispatchQueue.main.sync { MainActor.assumeIsolated { seen.thread = vm.thread; seen.input = vm.input } }
        }
        vm.mode = .kai; vm.input = "now"
        // run the call off the main actor's busy loop so onCall can hop to main
        await vm.submit()
        XCTAssertEqual(seen.thread.map(\.text), ["now"])
        XCTAssertEqual(seen.input, "")
    }

    func testGreenTwiceConcurrentlyCallsEngineOnce() async {
        let (vm, e) = make(); await vm.refresh()
        e.greenDelay = 200_000_000
        async let a: Void = vm.green("p1", "yes")
        async let b: Void = vm.green("p1", "yes")
        _ = await (a, b)
        XCTAssertEqual(e.calls.filter { $0 == "green:p1:yes" }.count, 1)
        XCTAssertTrue(vm.greening.isEmpty)
    }

    func testNewestGreenLightID() async {
        let (vm, e) = make(); await vm.refresh()
        e.kaiReply = KaiReply(picked: ["p1"], answers: ["p1": "a"], ranked: ["p1"], note: "")
        vm.mode = .kai
        vm.input = "one"; await vm.submit()
        let first = vm.newestGreenLightID
        vm.input = "two"; await vm.submit()
        XCTAssertNotNil(first)
        XCTAssertNotEqual(vm.newestGreenLightID, first)
        XCTAssertEqual(vm.thread.filter { $0.kind == .greenLight }.count, 2)
        XCTAssertEqual(vm.newestGreenLightID, vm.thread.last?.id)
    }
    // MARK: provider failure reason

    func testFailureReplyAppendsOneFailureWithRetryAndNoFallbackBubble() async {
        for mode in [InputMode.kai, .everyone, .oneOnOne] {
            let (vm, e) = make(3); await vm.refresh()
            e.replyError = "Gemini: HTTP 503: busy"
            vm.mode = mode; vm.oneOnOneProject = "p1"; vm.input = "hello"
            await vm.submit()
            XCTAssertEqual(vm.thread.count, 2, "\(mode)")
            XCTAssertEqual(vm.thread[0].speaker, .you)
            XCTAssertEqual(vm.thread[0].text, "hello")
            XCTAssertEqual(vm.thread[1].kind, .failure)
            XCTAssertEqual(vm.thread[1].text, "Models unavailable. Gemini: HTTP 503: busy")
            XCTAssertEqual(vm.thread[1].retryText, "hello")
            XCTAssertNil(vm.error)
            XCTAssertEqual(vm.input, "")
        }
    }

    func testRetryResubmitsSameTextOnce() async {
        let (vm, e) = make(3); await vm.refresh()
        e.replyError = "Gemini: busy"
        vm.mode = .oneOnOne; vm.oneOnOneProject = "p1"; vm.input = "hello"
        await vm.submit()
        e.replyError = ""
        await vm.retry(vm.thread[1])
        XCTAssertEqual(e.calls.filter { $0 == "say:p1:hello" }.count, 2)  // first try plus one retry
        XCTAssertEqual(vm.thread.filter { $0.speaker == .you && $0.text == "hello" }.count, 1)
        XCTAssertEqual(vm.thread.filter { $0.kind == .failure }.count, 0)
        XCTAssertEqual(vm.thread.last?.text, "ok p1")
    }

    func testRetryUsesStoredModeAndKeepsDraft() async {
        let (vm, e) = make(3); await vm.refresh()
        e.replyError = "Gemini: busy"
        vm.mode = .oneOnOne; vm.oneOnOneProject = "p1"; vm.input = "hello"
        await vm.submit()
        let failure = vm.thread[1]
        XCTAssertEqual(failure.retryMode, .oneOnOne); XCTAssertEqual(failure.retryProject, "p1")
        e.replyError = ""
        vm.mode = .everyone; vm.oneOnOneProject = "p2"; vm.input = "my draft"
        await vm.retry(failure)
        XCTAssertEqual(e.calls.last, "say:p1:hello")
        XCTAssertFalse(e.calls.contains("broadcast:hello"))
        XCTAssertEqual(vm.input, "my draft")
        XCTAssertEqual(vm.mode, .everyone); XCTAssertEqual(vm.oneOnOneProject, "p2")
    }

    func testOnlyNewestFailureIsLive() async {
        let (vm, e) = make(3); await vm.refresh()
        e.replyError = "x"
        vm.mode = .oneOnOne; vm.oneOnOneProject = "p1"
        vm.input = "one"; await vm.submit()
        vm.input = "two"; await vm.submit()
        let failures = vm.thread.filter { $0.kind == .failure }
        XCTAssertEqual(failures.count, 2)
        XCTAssertEqual(vm.newestFailureID, failures[1].id)
        XCTAssertNotEqual(vm.newestFailureID, failures[0].id)
    }

    func testThrownErrorKeepsOldBehaviour() async {
        let (vm, e) = make(3); await vm.refresh()
        e.throwing = true
        vm.mode = .oneOnOne; vm.oneOnOneProject = "p1"; vm.input = "hello"
        await vm.submit()
        XCTAssertTrue(vm.thread.isEmpty)
        XCTAssertEqual(vm.input, "hello")
        XCTAssertEqual(vm.error, "boom")
    }
}

final class Seen: @unchecked Sendable { var thread: [ThreadMessage] = []; var input = "?" }
