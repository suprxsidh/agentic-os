import Foundation

public struct BuildInfo: Decodable, Equatable, Sendable {
    public let id: String
    public let status: String
    public let request: String
    public init(id: String, status: String, request: String) { self.id = id; self.status = status; self.request = request }
}

public struct Manager: Decodable, Equatable, Sendable, Identifiable {
    public let project: String
    public let band: String
    public let character: String
    public let personality: String
    public let ask: String
    /// Short chip text built by the engine ("deck: stale since Aug 27. Revive, park, done?").
    /// Empty = no chip. Older engines send none: then the chip falls back to the ask.
    public let chip: String
    /// YYYY-MM-DD the ask was made, or "" when unknown.
    public let askSince: String
    public let greenLight: String
    public let deadlines: [String]
    public let seated: Bool
    public let build: BuildInfo?

    public var id: String { project }
    public var isStale: Bool { band == "stale" }
    public var isAsking: Bool { !chip.isEmpty }

    enum CodingKeys: String, CodingKey {
        case project, band, character, personality, ask, chip, deadlines, seated, build
        case greenLight = "green_light"
        case askSince = "ask_since"
    }

    public init(project: String, band: String = "active", character: String = "🙂",
                personality: String = "", ask: String = "", chip: String? = nil, askSince: String = "", greenLight: String = "",
                deadlines: [String] = [], seated: Bool = false, build: BuildInfo? = nil) {
        self.project = project; self.band = band; self.character = character
        self.personality = personality; self.ask = ask; self.chip = chip ?? ask; self.askSince = askSince; self.greenLight = greenLight
        self.deadlines = deadlines; self.seated = seated; self.build = build
    }
}

extension Manager {
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        project = try c.decode(String.self, forKey: .project)
        band = try c.decode(String.self, forKey: .band)
        character = try c.decode(String.self, forKey: .character)
        personality = try c.decode(String.self, forKey: .personality)
        ask = try c.decode(String.self, forKey: .ask)
        chip = try c.decodeIfPresent(String.self, forKey: .chip) ?? ask
        askSince = try c.decodeIfPresent(String.self, forKey: .askSince) ?? ""
        greenLight = try c.decode(String.self, forKey: .greenLight)
        deadlines = try c.decode([String].self, forKey: .deadlines)
        seated = try c.decode(Bool.self, forKey: .seated)
        build = try c.decodeIfPresent(BuildInfo.self, forKey: .build)
    }

    /// Oldest ask first, undated asks last, then by name.
    public static func askOrder(_ a: Manager, _ b: Manager) -> Bool {
        if a.askSince != b.askSince {
            if a.askSince.isEmpty { return false }
            if b.askSince.isEmpty { return true }
            return a.askSince < b.askSince
        }
        return a.project < b.project
    }
}

struct ManagerList: Decodable { let managers: [Manager] }
public struct SayReply: Decodable, Equatable, Sendable {
    public let project: String
    public let text: String
    /// Why the models failed ("Gemini: HTTP 503: busy"), or "" when one answered.
    public let error: String
    public init(project: String, text: String, error: String = "") { self.project = project; self.text = text; self.error = error }
    private enum CodingKeys: String, CodingKey { case project, text, error }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        project = try c.decode(String.self, forKey: .project)
        text = try c.decode(String.self, forKey: .text)
        error = try c.decodeIfPresent(String.self, forKey: .error) ?? ""
    }
}
public struct BroadcastReply: Decodable, Equatable, Sendable {
    public let answers: [String: String]
    public let error: String
    public init(answers: [String: String], error: String = "") { self.answers = answers; self.error = error }
    private enum CodingKeys: String, CodingKey { case answers, error }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        answers = try c.decode([String: String].self, forKey: .answers)
        error = try c.decodeIfPresent(String.self, forKey: .error) ?? ""
    }
}
public struct KaiAction: Decodable, Equatable, Sendable {
    public let project: String
    public let word: String
    public let ok: Bool
    public let message: String
    public init(project: String, word: String, ok: Bool, message: String) {
        self.project = project; self.word = word; self.ok = ok; self.message = message
    }
}
public struct KaiReply: Decodable, Equatable, Sendable {
    public let picked: [String]
    public let answers: [String: String]
    public let ranked: [String]
    public let note: String
    public let actions: [KaiAction]
    /// Quick-reply words for a walk-through question, or [] (e.g. "Active", "Stale", "Skip").
    public let choices: [String]
    /// Why the models failed, or "" when one answered.
    public let error: String
    public init(picked: [String], answers: [String: String], ranked: [String], note: String,
                actions: [KaiAction] = [], error: String = "", choices: [String] = []) {
        self.picked = picked; self.answers = answers; self.ranked = ranked; self.note = note
        self.actions = actions; self.error = error; self.choices = choices
    }
    private enum CodingKeys: String, CodingKey { case picked, answers, ranked, note, actions, error, choices }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        picked = try c.decode([String].self, forKey: .picked)
        answers = try c.decode([String: String].self, forKey: .answers)
        ranked = try c.decode([String].self, forKey: .ranked)
        note = try c.decode(String.self, forKey: .note)
        actions = try c.decodeIfPresent([KaiAction].self, forKey: .actions) ?? []
        choices = try c.decodeIfPresent([String].self, forKey: .choices) ?? []
        error = try c.decodeIfPresent(String.self, forKey: .error) ?? ""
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

public struct ThreadMessage: Identifiable, Equatable, Sendable {
    public enum Speaker: Equatable, Sendable { case you, kai, manager(String), system }
    public enum Kind: Equatable, Sendable { case say, note, failure, greenLight }
    public let id: Int
    public let speaker: Speaker
    public let kind: Kind
    public let text: String
    /// Only set for `.greenLight`.
    public let ranked: [String]
    /// Only set for a model-failure `.failure`: the text to send again.
    public let retryText: String?
    /// The mode and project the failed message was sent with, so Retry sends it the same way.
    public let retryMode: InputMode?
    public let retryProject: String?
    /// Quick-reply buttons under a walk-through question. Empty for every other message.
    public let choices: [String]
    public init(id: Int, speaker: Speaker, kind: Kind, text: String, ranked: [String] = [], retryText: String? = nil,
                retryMode: InputMode? = nil, retryProject: String? = nil, choices: [String] = []) {
        self.choices = choices
        self.retryMode = retryMode; self.retryProject = retryProject
        self.id = id; self.speaker = speaker; self.kind = kind; self.text = text; self.ranked = ranked
        self.retryText = retryText
    }
}

/// One option button on an inbox card.
public struct InboxButton: Decodable, Equatable, Sendable, Identifiable {
    public let key: String
    public let label: String
    public let isDefault: Bool
    public var id: String { key }
    enum CodingKeys: String, CodingKey { case key, label, isDefault = "default" }
    public init(key: String, label: String, isDefault: Bool = false) { self.key = key; self.label = label; self.isDefault = isDefault }
}

/// A pending question from Kai's inbox, decoded from `inbox.render_card`.
public struct InboxCard: Decodable, Equatable, Sendable, Identifiable {
    public let id: String
    public let project: String
    public let kind: String
    public let size: String
    public let question: String
    public let defaultKey: String?
    public let deadline: String?
    public let buttons: [InboxButton]
    public let freeText: Bool
    public let later: Bool
    enum CodingKeys: String, CodingKey {
        case id, project, kind, size, question, deadline, buttons, later
        case defaultKey = "default", freeText = "free_text"
    }
    public init(id: String, project: String, kind: String = "decision", size: String = "S", question: String,
                defaultKey: String? = nil, deadline: String? = nil, buttons: [InboxButton] = [],
                freeText: Bool = false, later: Bool = true) {
        self.id = id; self.project = project; self.kind = kind; self.size = size; self.question = question
        self.defaultKey = defaultKey; self.deadline = deadline; self.buttons = buttons
        self.freeText = freeText; self.later = later
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        project = try c.decode(String.self, forKey: .project)
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? ""
        size = try c.decodeIfPresent(String.self, forKey: .size) ?? ""
        question = try c.decode(String.self, forKey: .question)
        defaultKey = try c.decodeIfPresent(String.self, forKey: .defaultKey)
        deadline = try c.decodeIfPresent(String.self, forKey: .deadline)
        buttons = try c.decodeIfPresent([InboxButton].self, forKey: .buttons) ?? []
        freeText = try c.decodeIfPresent(Bool.self, forKey: .freeText) ?? false
        later = try c.decodeIfPresent(Bool.self, forKey: .later) ?? true
    }
}

/// One of tonight's picks on the evening card.
public struct OpeningPick: Decodable, Equatable, Sendable {
    public let project: String
    public let reason: String
    public let step: String
    public init(project: String, reason: String = "", step: String = "") {
        self.project = project; self.reason = reason; self.step = step
    }
    enum CodingKeys: String, CodingKey { case project, reason, step }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        project = try c.decode(String.self, forKey: .project)
        reason = try c.decodeIfPresent(String.self, forKey: .reason) ?? ""
        step = try c.decodeIfPresent(String.self, forKey: .step) ?? ""
    }
}

/// Kai speaks first: reply to `agentic kai opening --json`. `show` is false when the evening card
/// was already shown (or there is nothing to say). `choices` are the stale-project quick replies.
public struct Opening: Decodable, Equatable, Sendable {
    public let show: Bool
    public let text: String
    public let choices: [String]
    public let picks: [OpeningPick]
    public let stale: String
    public let inbox: [InboxCard]
    public static let none = Opening(show: false)
    public init(show: Bool, text: String = "", choices: [String] = [], picks: [OpeningPick] = [],
                stale: String = "", inbox: [InboxCard] = []) {
        self.show = show; self.text = text; self.choices = choices; self.picks = picks
        self.stale = stale; self.inbox = inbox
    }
    enum CodingKeys: String, CodingKey { case show, text, choices, picks, stale, inbox }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        show = try c.decodeIfPresent(Bool.self, forKey: .show) ?? false
        text = try c.decodeIfPresent(String.self, forKey: .text) ?? ""
        choices = try c.decodeIfPresent([String].self, forKey: .choices) ?? []
        picks = try c.decodeIfPresent([OpeningPick].self, forKey: .picks) ?? []
        stale = try c.decodeIfPresent(String.self, forKey: .stale) ?? ""
        inbox = try c.decodeIfPresent([InboxCard].self, forKey: .inbox) ?? []
    }
}

/// Reply to `inbox answer` and `inbox later`.
public struct InboxReply: Decodable, Equatable, Sendable {
    public let ok: Bool
    public let status: String
    public let message: String
    public init(ok: Bool, status: String = "", message: String = "") { self.ok = ok; self.status = status; self.message = message }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? false
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? ""
        message = try c.decodeIfPresent(String.self, forKey: .message) ?? ""
    }
    enum CodingKeys: String, CodingKey { case ok, status, message }
}
