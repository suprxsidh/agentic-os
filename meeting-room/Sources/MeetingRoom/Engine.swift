import Foundation

public protocol Engine: Sendable {
    func list() async throws -> [Manager]
    func say(_ project: String, _ text: String) async throws -> SayReply
    func broadcast(_ text: String) async throws -> BroadcastReply
    func kai(_ text: String) async throws -> KaiReply
    func green(_ project: String, _ word: String) async throws -> String
    /// Tell the engine he has seen the asks: it stops repeating notifications.
    func ack() async throws
    func stopBuild(_ project: String) async throws -> String
    func inboxList() async throws -> [InboxCard]
    func inboxAnswer(_ id: String, _ choice: String) async throws -> InboxReply
    func inboxLater(_ id: String) async throws -> InboxReply
    /// Kai speaks first: the evening card, once per evening. `show` false = nothing to say.
    func opening() async throws -> Opening
}

/// Engines that do not know the inbox show no cards, and say nothing first.
public extension Engine {
    func opening() async throws -> Opening { .none }
    func inboxList() async throws -> [InboxCard] { [] }
    func inboxAnswer(_ id: String, _ choice: String) async throws -> InboxReply { InboxReply(ok: false, status: "unsupported", message: "Inbox is not available.") }
    func inboxLater(_ id: String) async throws -> InboxReply { InboxReply(ok: false, status: "unsupported", message: "Inbox is not available.") }
}

final class DataBox: @unchecked Sendable { var data = Data() }

/// Runs `agentic managers ...` with an argument array. No shell.
public struct ProcessEngine: Engine {
    let binary: URL?

    public init(binary: URL? = ProcessEngine.locate()) { self.binary = binary }

    public static func locate() -> URL? {
        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser.path
        for p in ["\(home)/.local/bin/agentic", "/opt/homebrew/bin/agentic"] where fm.isExecutableFile(atPath: p) {
            return URL(fileURLWithPath: p)
        }
        let w = Process()
        w.executableURL = URL(fileURLWithPath: "/usr/bin/which")
        w.arguments = ["agentic"]
        let out = Pipe(); w.standardOutput = out; w.standardError = Pipe()
        guard (try? w.run()) != nil else { return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        w.waitUntilExit()
        let s = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        return s.isEmpty ? nil : URL(fileURLWithPath: s)
    }

    /// Run and return stdout. Text starting with "-" goes after "--".
    func run(_ args: [String]) async throws -> Data {
        guard let binary else { throw EngineError.binaryNotFound }
        return try await withCheckedThrowingContinuation { cont in
            DispatchQueue.global().async {
                let p = Process()
                p.executableURL = binary
                p.arguments = args
                var env = ProcessInfo.processInfo.environment
                env["PATH"] = (env["PATH"] ?? "") + ":/opt/homebrew/bin:/usr/local/bin"
                p.environment = env
                let out = Pipe(), err = Pipe()
                p.standardOutput = out; p.standardError = err
                do { try p.run() } catch { cont.resume(throwing: EngineError.failed("\(error)")); return }
                // Drain stderr on its own thread so a chatty child cannot fill a pipe and hang.
                let errBox = DataBox()
                let errDone = DispatchGroup()
                errDone.enter()
                DispatchQueue.global().async {
                    errBox.data = err.fileHandleForReading.readDataToEndOfFile()
                    errDone.leave()
                }
                let data = out.fileHandleForReading.readDataToEndOfFile()
                errDone.wait()
                let errData = errBox.data
                p.waitUntilExit()
                if p.terminationStatus != 0 {
                    // The CLI exits 1 on every real error and prints {"error": ...}.
                    if let e = try? JSONDecoder().decode(ErrorReply.self, from: data) {
                        cont.resume(throwing: EngineError.failed(e.error)); return
                    }
                    let msg = String(decoding: errData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                    cont.resume(throwing: EngineError.failed(msg.isEmpty ? "agentic exited \(p.terminationStatus)" : msg))
                    return
                }
                cont.resume(returning: data)
            }
        }
    }

    public func list() async throws -> [Manager] {
        try Self.decode(ManagerList.self, from: await run(["managers", "list", "--json"])).managers
    }
    public func say(_ project: String, _ text: String) async throws -> SayReply {
        try Self.decode(SayReply.self, from: await run(Self.sayArgs(project, text)))
    }
    public func broadcast(_ text: String) async throws -> BroadcastReply {
        try Self.decode(BroadcastReply.self, from: await run(Self.broadcastArgs(text)))
    }
    public func kai(_ text: String) async throws -> KaiReply {
        try Self.decode(KaiReply.self, from: await run(Self.kaiArgs(text)))
    }
    public func green(_ project: String, _ word: String) async throws -> String {
        try Self.decode(MessageReply.self, from: await run(Self.greenArgs(project, word))).message
    }

    public func stopBuild(_ project: String) async throws -> String {
        try Self.decode(MessageReply.self, from: await run(Self.stopBuildArgs(project))).message
    }

    public func ack() async throws { _ = try await run(Self.ackArgs) }

    public func inboxList() async throws -> [InboxCard] {
        try Self.decode([InboxCard].self, from: await run(Self.inboxListArgs))
    }
    public func inboxAnswer(_ id: String, _ choice: String) async throws -> InboxReply {
        try Self.decode(InboxReply.self, from: await run(Self.inboxAnswerArgs(id, choice)))
    }
    public func inboxLater(_ id: String) async throws -> InboxReply {
        try Self.decode(InboxReply.self, from: await run(Self.inboxLaterArgs(id)))
    }

    public func opening() async throws -> Opening {
        try Self.decode(Opening.self, from: await run(Self.openingArgs))
    }

    static let openingArgs = ["kai", "opening", "--json"]
    static let inboxListArgs = ["inbox", "list", "--json"]
    static func inboxAnswerArgs(_ id: String, _ choice: String) -> [String] { ["inbox", "answer", "--via", "room", "--", id, choice] }
    static func inboxLaterArgs(_ id: String) -> [String] { ["inbox", "later", "--", id] }

    static let ackArgs = ["managers", "ack"]

    // Positionals go after "--" so a project or text that starts with "-" is not an option.
    static func sayArgs(_ project: String, _ text: String) -> [String] { ["managers", "say", "--", project, text] }
    static func broadcastArgs(_ text: String) -> [String] { ["managers", "broadcast", "--", text] }
    static func kaiArgs(_ text: String) -> [String] { ["managers", "kai", "--", text] }
    static func greenArgs(_ project: String, _ word: String) -> [String] { ["managers", "green", "--", project, word] }

    static func stopBuildArgs(_ project: String) -> [String] { ["managers", "stopbuild", "--", project] }

    static func decode<T: Decodable>(_ t: T.Type, from data: Data) throws -> T {
        do { return try JSONDecoder().decode(t, from: data) }
        catch { throw EngineError.failed("Bad reply from agentic: \(error)") }
    }
}
