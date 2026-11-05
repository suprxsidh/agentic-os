import Foundation

public struct Manager: Decodable, Equatable, Sendable, Identifiable {
    public let project: String
    public let band: String
    public let character: String
    public let personality: String
    public let ask: String
    public let greenLight: String
    public let deadlines: [String]
    public let seated: Bool

    public var id: String { project }
    public var isStale: Bool { band == "stale" }
    public var isAsking: Bool { !ask.isEmpty }

    enum CodingKeys: String, CodingKey {
        case project, band, character, personality, ask, deadlines, seated
        case greenLight = "green_light"
    }

    public init(project: String, band: String = "active", character: String = "🙂",
                personality: String = "", ask: String = "", greenLight: String = "",
                deadlines: [String] = [], seated: Bool = false) {
        self.project = project; self.band = band; self.character = character
        self.personality = personality; self.ask = ask; self.greenLight = greenLight
        self.deadlines = deadlines; self.seated = seated
    }
}

struct ManagerList: Decodable { let managers: [Manager] }
public struct SayReply: Decodable, Equatable, Sendable { public let project: String; public let text: String
    public init(project: String, text: String) { self.project = project; self.text = text } }
struct BroadcastReply: Decodable { let answers: [String: String] }
public struct KaiReply: Decodable, Equatable, Sendable {
    public let picked: [String]
    public let answers: [String: String]
    public let ranked: [String]
    public let note: String
    public init(picked: [String], answers: [String: String], ranked: [String], note: String) {
        self.picked = picked; self.answers = answers; self.ranked = ranked; self.note = note
    }
}
struct MessageReply: Decodable { let message: String }
struct ErrorReply: Decodable { let error: String }

public enum EngineError: Error, Equatable, LocalizedError {
    case binaryNotFound
    case failed(String)
    public var errorDescription: String? {
        switch self {
        case .binaryNotFound: return "Cannot find the agentic command."
        case .failed(let m): return m
        }
    }
}
