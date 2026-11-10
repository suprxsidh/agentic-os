import Foundation

/// Canned, deterministic engine for screenshots and tests. No process, no network, no brain.
public struct DemoEngine: Engine {
    public init() {}

    public func list() async throws -> [Manager] {
        [
            Manager(project: "nebula", band: "active", character: "🦊", personality: "Curious and direct",
                    ask: "Pick a name for the beta", askSince: "2026-11-02", seated: true),
            Manager(project: "paperplane", band: "active", character: "🐙", personality: "Calm, brief",
                    build: BuildInfo(id: "demo0001", status: "running", request: "Add dark mode to the landing page")),
            Manager(project: "orchard", band: "stale", character: "🦉", personality: "Careful"),
            Manager(project: "glasshouse", band: "active", character: "🐳", personality: "Warm",
                    build: BuildInfo(id: "demo0002", status: "finished", request: "Fix the login redirect")),
            Manager(project: "tidepool", band: "active", character: "🦦", personality: "Playful"),
            Manager(project: "sparrow", band: "active", character: "🐦", personality: "Quick"),
            Manager(project: "lumen", band: "active", character: "🦋", personality: "Gentle"),
            Manager(project: "quarry", band: "active", character: "🐻", personality: "Blunt"),
        ]
    }

    static let longText: String = {
        let s = "The build is steady and the tests pass. I cleaned up the config and the docs. Next I will wire the new screen. "
        var out = ""
        while out.count < 600 { out += s }
        return String(out.prefix(600))
    }()

    public func say(_ project: String, _ text: String) async throws -> SayReply {
        SayReply(project: project, text: project == "nebula" ? Self.longText : "Short answer from \(project): all good.")
    }

    public func broadcast(_ text: String) async throws -> BroadcastReply {
        BroadcastReply(answers: Dictionary(uniqueKeysWithValues: try await list().map { ($0.project, "\($0.project) is on track.") }))
    }

    public func kai(_ text: String) async throws -> KaiReply {
        KaiReply(
            picked: ["nebula", "paperplane"],
            answers: ["nebula": Self.longText, "paperplane": "The dark mode build is running."],
            ranked: ["nebula", "paperplane"],
            note: "I looked at your projects. Two fit.",
            actions: [
                KaiAction(project: "paperplane", word: "go", ok: false, message: "build job open"),
            ])
    }

    public func green(_ project: String, _ word: String) async throws -> String { "ok" }
    public func ack() async throws {}
    public func stopBuild(_ project: String) async throws -> String { "stopped" }
}
