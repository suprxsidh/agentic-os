import XCTest
@testable import MeetingRoomCore

final class EngineTests: XCTestCase {
    func testDecodesListFixture() throws {
        let json = """
        {"managers": [
          {"project": "FinTrack", "band": "stale", "character": "🦋", "personality": "calm",
           "ask": "", "green_light": "", "deadlines": [], "seated": false},
          {"project": "outlier", "band": "active", "character": "🦊", "personality": "",
           "ask": "tonight?", "ask_since": "2026-11-03", "green_light": "yes", "deadlines": ["2026-11-08 demo"], "seated": true}
        ]}
        """.data(using: .utf8)!
        let list = try ProcessEngine.decode(ManagerList.self, from: json).managers
        XCTAssertEqual(list.count, 2)
        XCTAssertTrue(list[0].isStale)
        XCTAssertFalse(list[0].isAsking)
        XCTAssertEqual(list[1].greenLight, "yes")
        XCTAssertEqual(list[1].deadlines, ["2026-11-08 demo"])
        XCTAssertTrue(list[1].isAsking && list[1].seated)
        XCTAssertEqual(list[1].askSince, "2026-11-03")
        XCTAssertEqual(list[0].askSince, "")  // old JSON without the key
    }

    func testChipFromEngineHidesExcludedAsk() throws {
        let json = """
        {"managers": [
          {"project": "deck", "band": "stale", "character": "x", "personality": "", "ask": "raw owner text",
           "chip": "deck: stale since Aug 27. Revive, park, done?", "green_light": "", "deadlines": [], "seated": false},
          {"project": "vyoma", "band": "active", "character": "x", "personality": "", "ask": "raw",
           "chip": "", "green_light": "", "deadlines": [], "seated": false}
        ]}
        """.data(using: .utf8)!
        let list = try ProcessEngine.decode(ManagerList.self, from: json).managers
        XCTAssertEqual(list[0].chip, "deck: stale since Aug 27. Revive, park, done?")
        XCTAssertTrue(list[0].isAsking)
        XCTAssertFalse(list[1].isAsking)  // engine sent an empty chip: nothing shows
    }

    func testStopBuildArgs() {
        XCTAssertEqual(ProcessEngine.stopBuildArgs("boardom"), ["managers", "stopbuild", "--", "boardom"])
    }

    func testDecodesBuildInfo() throws {
        func one(_ extra: String) throws -> Manager {
            let json = """
            {"managers": [{"project": "b", "band": "active", "character": "x", "personality": "",
             "ask": "", "green_light": "", "deadlines": [], "seated": false\(extra)}]}
            """.data(using: .utf8)!
            return try ProcessEngine.decode(ManagerList.self, from: json).managers[0]
        }
        XCTAssertEqual(try one(", \"build\": {\"id\": \"ab12\", \"status\": \"running\", \"request\": \"add dark mode\"}").build,
                       BuildInfo(id: "ab12", status: "running", request: "add dark mode"))
        XCTAssertNil(try one("").build)
        XCTAssertNil(try one(", \"build\": null").build)
    }

    func testDecodesKaiReply() throws {
        let json = #"{"picked":["a"],"answers":{"a":"hi"},"ranked":["a"],"note":"ok"}"#.data(using: .utf8)!
        let r = try ProcessEngine.decode(KaiReply.self, from: json)
        XCTAssertEqual(r.picked, ["a"]); XCTAssertEqual(r.note, "ok")
    }

    func testKaiReplyDecodesActions() throws {
        let j = #"{"picked":[],"answers":{},"ranked":[],"note":"n","actions":[{"project":"gravbox","word":"closed","ok":true,"message":"m"}]}"#.data(using: .utf8)!
        let r = try ProcessEngine.decode(KaiReply.self, from: j)
        XCTAssertEqual(r.actions, [KaiAction(project: "gravbox", word: "closed", ok: true, message: "m")])
        let j2 = #"{"picked":[],"answers":{},"ranked":[],"note":"n"}"#.data(using: .utf8)!
        XCTAssertEqual(try ProcessEngine.decode(KaiReply.self, from: j2).actions, [])
    }

    func testErrorFieldDecodesWithAndWithout() throws {
        let kai = #"{"picked":[],"answers":{},"ranked":[],"note":"n","error":"Gemini: busy"}"#.data(using: .utf8)!
        XCTAssertEqual(try ProcessEngine.decode(KaiReply.self, from: kai).error, "Gemini: busy")
        let kai0 = #"{"picked":[],"answers":{},"ranked":[],"note":"n"}"#.data(using: .utf8)!
        XCTAssertEqual(try ProcessEngine.decode(KaiReply.self, from: kai0).error, "")
        let say = #"{"project":"a","text":"t","build":null,"error":"NVIDIA: HTTP 500"}"#.data(using: .utf8)!
        XCTAssertEqual(try ProcessEngine.decode(SayReply.self, from: say).error, "NVIDIA: HTTP 500")
        let say0 = #"{"project":"a","text":"t","build":null}"#.data(using: .utf8)!
        XCTAssertEqual(try ProcessEngine.decode(SayReply.self, from: say0).error, "")
        let b = #"{"answers":{"a":"x"},"error":"Gemini: busy"}"#.data(using: .utf8)!
        let br = try ProcessEngine.decode(BroadcastReply.self, from: b)
        XCTAssertEqual(br.answers, ["a": "x"]); XCTAssertEqual(br.error, "Gemini: busy")
        let b0 = #"{"answers":{"a":"x"}}"#.data(using: .utf8)!
        XCTAssertEqual(try ProcessEngine.decode(BroadcastReply.self, from: b0).error, "")
    }

    func testMissingBinaryThrows() async {
        let e = ProcessEngine(binary: nil)
        do { _ = try await e.list(); XCTFail("should throw") }
        catch { XCTAssertEqual(error as? EngineError, .binaryNotFound) }
    }

    func testPositionalsComeAfterDoubleDash() {
        XCTAssertEqual(ProcessEngine.sayArgs("-x", "-hi"), ["managers", "say", "--", "-x", "-hi"])
        XCTAssertEqual(ProcessEngine.greenArgs("-x", "yes"), ["managers", "green", "--", "-x", "yes"])
        XCTAssertEqual(ProcessEngine.broadcastArgs("-hi"), ["managers", "broadcast", "--", "-hi"])
        XCTAssertEqual(ProcessEngine.ackArgs, ["managers", "ack"])
        XCTAssertEqual(ProcessEngine.kaiArgs("-hi"), ["managers", "kai", "--", "-hi"])
    }

    func testChattyStderrDoesNotHang() async {
        let e = ProcessEngine(binary: URL(fileURLWithPath: "/bin/sh"))
        let script = "head -c 300000 /dev/zero | tr '\\0' x >&2; echo '{\"managers\": []}'"
        let done = expectation(description: "run returns")
        let box = ResultBox()
        Task.detached {
            box.data = try? await e.run(["-c", script])
            done.fulfill()
        }
        await fulfillment(of: [done], timeout: 15)
        XCTAssertEqual(box.data.map { String(decoding: $0, as: UTF8.self) }, "{\"managers\": []}\n")
    }

    /// A fake `agentic` that prints `json` and exits with `code`, run through the real `run` path.
    private func fakeAgentic(json: String, code: Int32 = 0) throws -> ProcessEngine {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let reply = dir.appendingPathComponent("reply.json")
        try json.write(to: reply, atomically: true, encoding: .utf8)
        let script = dir.appendingPathComponent("agentic")
        try "#!/bin/sh\ncat '\(reply.path)'\nexit \(code)\n".write(to: script, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: script.path)
        return ProcessEngine(binary: script)
    }

    func testGoodReplyWithEmptyErrorDecodes() async throws {
        let say = try fakeAgentic(json: #"{"project":"a","text":"t","build":null,"error":""}"#)
        let r = try await say.say("a", "hi")
        XCTAssertEqual(r.text, "t"); XCTAssertEqual(r.error, "")
        let b = try fakeAgentic(json: #"{"answers":{"a":"x"},"error":""}"#)
        let br = try await b.broadcast("hi")
        XCTAssertEqual(br.answers, ["a": "x"]); XCTAssertEqual(br.error, "")
        let k = try fakeAgentic(json: #"{"picked":[],"answers":{},"ranked":[],"note":"n","actions":[],"error":""}"#)
        let kr = try await k.kai("hi")
        XCTAssertEqual(kr.note, "n"); XCTAssertEqual(kr.error, "")
    }

    func testExitZeroWithErrorTextIsAReplyNotAThrow() async throws {
        let say = try fakeAgentic(json: #"{"project":"a","text":"fixed","build":null,"error":"Gemini: busy"}"#)
        let r = try await say.say("a", "hi")
        XCTAssertEqual(r.error, "Gemini: busy")
        let b = try fakeAgentic(json: #"{"answers":{"a":"x"},"error":"Gemini: busy"}"#)
        let br = try await b.broadcast("hi")
        XCTAssertEqual(br.error, "Gemini: busy")
        let k = try fakeAgentic(json: #"{"picked":[],"answers":{},"ranked":[],"note":"n","error":"Gemini: busy"}"#)
        let kr = try await k.kai("hi")
        XCTAssertEqual(kr.error, "Gemini: busy")
    }

    func testNonZeroExitWithErrorJsonStillThrows() async throws {
        let e = try fakeAgentic(json: #"{"error":"boom"}"#, code: 1)
        do { _ = try await e.say("a", "hi"); XCTFail("should throw") }
        catch { XCTAssertEqual(error as? EngineError, .failed("boom")) }
        do { _ = try await e.broadcast("hi"); XCTFail("should throw") }
        catch { XCTAssertEqual(error as? EngineError, .failed("boom")) }
        do { _ = try await e.kai("hi"); XCTFail("should throw") }
        catch { XCTAssertEqual(error as? EngineError, .failed("boom")) }
    }
}

final class ResultBox: @unchecked Sendable { var data: Data? }
