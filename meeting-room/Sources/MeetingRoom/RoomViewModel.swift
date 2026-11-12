import Foundation
import Combine

public enum InputMode: String, CaseIterable, Identifiable, Sendable {
    case everyone = "Everyone"
    case kai = "Kai"
    case oneOnOne = "One-on-one"
    public var id: String { rawValue }
}

@MainActor
public final class RoomViewModel: ObservableObject {
    public static let seatCap = 6
    static let threadCap = 200

    @Published public private(set) var managers: [Manager] = []
    @Published public private(set) var seatedNames: [String] = []
    @Published public private(set) var bubbles: [String: String] = [:]
    @Published public private(set) var ranked: [String] = []
    @Published public private(set) var kaiNote = ""
    @Published public private(set) var kaiActions: [KaiAction] = []
    @Published public private(set) var greenResults: [String: String] = [:]
    @Published public private(set) var thread: [ThreadMessage] = []
    @Published public private(set) var busy = false
    /// Projects with a stop request in flight.
    @Published public private(set) var stopping: Set<String> = []
    /// Projects with a green-light call in flight.
    @Published public private(set) var greening: Set<String> = []
    @Published public private(set) var error: String?
    /// Pending questions from Kai's inbox, oldest first as the engine lists them.
    @Published public private(set) var inboxCards: [InboxCard] = []
    /// Card ids with an answer or later call in flight.
    @Published public private(set) var inboxBusy: Set<String> = []
    @Published public var mode: InputMode = .kai
    @Published public var oneOnOneProject: String?
    @Published public var input = ""
    /// Rises each time a banner click asks the reply box to take the cursor.
    @Published public var focusTick = 0

    private let engine: Engine
    private var nextMessageID = 1

    @discardableResult
    private func append(_ speaker: ThreadMessage.Speaker, _ kind: ThreadMessage.Kind, _ text: String, ranked: [String] = [], retryText: String? = nil,
                        retryMode: InputMode? = nil, retryProject: String? = nil, choices: [String] = []) -> Int {
        let id = nextMessageID
        thread.append(ThreadMessage(id: id, speaker: speaker, kind: kind, text: text, ranked: ranked, retryText: retryText,
                                   retryMode: retryMode, retryProject: retryProject, choices: choices))
        nextMessageID += 1
        if thread.count > Self.threadCap { thread.removeFirst(thread.count - Self.threadCap) }
        return id
    }

    /// The id of the newest green-light card, the only one whose buttons work.
    public var newestGreenLightID: Int? { thread.last(where: { $0.kind == .greenLight })?.id }

    /// The id of the newest model-failure message, the only one whose Retry works.
    public var newestFailureID: Int? { Self.newestFailureID(in: thread) }

    static func newestFailureID(in thread: [ThreadMessage]) -> Int? {
        thread.last(where: { $0.kind == .failure && $0.retryText != nil })?.id
    }

    /// The id of the newest message with quick-reply buttons, if nothing came after it
    /// except manager lines. Older buttons are dead.
    public var newestChoicesID: Int? {
        guard let last = thread.last(where: { !$0.choices.isEmpty }) else { return nil }
        let after = thread.drop(while: { $0.id != last.id }).dropFirst()
        return after.contains(where: { $0.speaker == .you }) ? nil : last.id
    }

    /// A quick-reply click sends the same text as typing it, to Kai. His draft stays.
    public func quickReply(_ word: String) async {
        guard !busy else { return }
        let draft = input, savedMode = mode
        mode = .kai
        input = word
        await submit()
        mode = savedMode
        if input != word || !draft.isEmpty { input = draft }
    }

    public init(engine: Engine) { self.engine = engine }

    public var seated: [Manager] {
        seatedNames.compactMap { n in managers.first { $0.project == n } }
    }

    /// Managers with an ask, oldest ask first, then by name.
    public var asking: [Manager] { managers.filter { $0.isAsking }.sorted(by: Manager.askOrder) }

    /// "date project text", soonest date first.
    public var deadlines: [(project: String, line: String)] {
        managers.flatMap { m in m.deadlines.map { (m.project, $0) } }
            .sorted { $0.1 < $1.1 }
    }

    /// project -> avatar emoji, for rows that must not watch the whole model.
    public var characters: [String: String] {
        Dictionary(managers.map { ($0.project, $0.character) }, uniquingKeysWith: { a, _ in a })
    }

    public var offscreenCount: Int { max(0, managers.count - seatedNames.count) }

    /// Seat the named managers first, then keep whoever sat before. Never more than 6.
    public func seat(_ names: [String]) {
        var out: [String] = []
        for n in names + seatedNames where !out.contains(n) && managers.contains(where: { $0.project == n }) {
            out.append(n)
        }
        seatedNames = Array(out.prefix(Self.seatCap))
    }

    /// Opening the window means he has seen the asks. A failed ack is not an error to show.
    private func ackAsks() async { try? await engine.ack() }

    public func appLaunched() async { await ackAsks(); await refresh(); await showOpening() }
    public func appBecameActive() async { await ackAsks(); await refresh(); await showOpening() }

    private var openingBusy = false

    /// Kai speaks first. The engine decides (once per evening); a card becomes her first thread
    /// message, with the stale-project quick replies. Her inbox cards show at once. A failure shows nothing.
    public func showOpening() async {
        guard !openingBusy else { return }
        openingBusy = true
        defer { openingBusy = false }
        guard let o = try? await engine.opening(), o.show, !o.text.isEmpty else { return }
        append(.kai, .note, o.text, choices: o.choices)
        if !o.inbox.isEmpty, o.inbox != inboxCards { inboxCards = o.inbox }
    }

    public func refresh() async {
        do {
            managers = try await engine.list()
            seatedNames = []
            // Same rule as the engine: closed managers never sit. Asking managers first
            // (oldest ask first), then the engine's picks, then active ones as fill.
            let open = managers.filter { $0.band != "hard_completed" }
            seat(open.filter { $0.isAsking }.sorted(by: Manager.askOrder).map(\.project)
                 + open.filter { $0.seated }.map(\.project)
                 + open.filter { $0.band != "stale" && $0.band != "completed" }.map(\.project))
            // A refresh that lands after a banner click must not unseat the manager he opened.
            if mode == .oneOnOne, let p = oneOnOneProject { seat([p]) }
            error = nil
        } catch { self.error = error.localizedDescription }
    }

    /// Re-read the list without resetting who sits where.
    private func reload() async {
        if let m = try? await engine.list() { managers = m; seatedNames = seatedNames.filter { n in m.contains { $0.project == n } } }
    }

    /// The note already says what ran, so only failures get their own line.
    public var failedKaiActions: [KaiAction] { kaiActions.filter { !$0.ok } }

    public func submit() async {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !busy else { return }
        if mode == .oneOnOne && oneOnOneProject == nil { error = "Pick a manager first."; return }
        busy = true; error = nil
        defer { busy = false }
        // His message shows at once. A failed call takes it back and restores the text.
        let sentID = append(.you, .say, text)
        input = ""
        do {
            switch mode {
            case .everyone:
                let reply = try await engine.broadcast(text)
                if !reply.error.isEmpty { modelsFailed(reply.error, text); break }
                let answers = reply.answers
                kaiNote = ""; kaiActions = []; ranked = []
                seat(answers.keys.sorted())
                for (k, v) in answers { bubbles[k] = v.isEmpty ? "…" : v }
                for k in answers.keys.sorted() { let v = answers[k] ?? ""; append(.manager(k), .say, v.isEmpty ? "…" : v) }
            case .kai:
                let r = try await engine.kai(text)
                if !r.error.isEmpty { modelsFailed(r.error, text); break }
                kaiNote = r.note
                kaiActions = r.actions
                ranked = r.ranked
                seat(r.picked)
                for (k, v) in r.answers { bubbles[k] = v.isEmpty ? "…" : v }
                if !r.note.isEmpty { append(.kai, .note, r.note, choices: r.choices) }
                for a in failedKaiActions { append(.kai, .failure, "✗ \(a.project): \(a.message)") }
                let order = r.ranked + r.answers.keys.filter { !r.ranked.contains($0) }.sorted()
                for k in order {
                    guard let v = r.answers[k] else { continue }
                    append(.manager(k), .say, v.isEmpty ? "…" : v)
                }
                if !r.ranked.isEmpty { append(.system, .greenLight, "Kai ranked these. Green-light one?", ranked: r.ranked) }
            case .oneOnOne:
                let p = oneOnOneProject!
                let r = try await engine.say(p, text)
                if !r.error.isEmpty { modelsFailed(r.error, text); break }
                kaiActions = []
                seat([p])
                bubbles[p] = r.text.isEmpty ? "…" : r.text
                append(.manager(p), .say, r.text.isEmpty ? "…" : r.text)
            }
            await reload()
        } catch {
            thread.removeAll { $0.id == sentID }
            input = text
            self.error = error.localizedDescription
        }
    }

    /// Every model failed. His message stays; one red line says why and offers a retry.
    /// The engine's fixed fallback lines are not shown as Kai or manager bubbles.
    private func modelsFailed(_ reason: String, _ sent: String) {
        kaiNote = ""; kaiActions = []; ranked = []
        append(.system, .failure, "Models unavailable. \(reason)", retryText: sent,
               retryMode: mode, retryProject: mode == .oneOnOne ? oneOnOneProject : nil)
    }

    /// Send a failed message again, the way it was first sent. The failed row and the
    /// "you" row before it go away, so the thread shows the message once. His draft stays.
    public func retry(_ message: ThreadMessage) async {
        guard !busy, let text = message.retryText,
              let idx = thread.firstIndex(where: { $0.id == message.id }) else { return }
        var drop: Set<Int> = [message.id]
        if idx > 0, thread[idx - 1].speaker == .you, thread[idx - 1].text == text { drop.insert(thread[idx - 1].id) }
        thread.removeAll { drop.contains($0.id) }
        let draft = input, savedMode = mode, savedProject = oneOnOneProject
        mode = message.retryMode ?? mode
        if let p = message.retryProject { oneOnOneProject = p }
        input = text
        await submit()
        mode = savedMode; oneOnOneProject = savedProject
        // A thrown error puts the text back in the box. Keep it there unless a draft was waiting.
        if input != text || !draft.isEmpty { input = draft }
    }

    public func green(_ project: String, _ word: String) async {
        guard !greening.contains(project) else { return }
        greening.insert(project)
        defer { greening.remove(project) }
        do {
            greenResults[project] = try await engine.green(project, word)
            await reload()
        } catch { self.error = error.localizedDescription }
    }

    public func stopBuild(_ project: String) async {
        guard !stopping.contains(project) else { return }
        stopping.insert(project)
        defer { stopping.remove(project) }
        do {
            greenResults[project] = try await engine.stopBuild(project)
            await reload()
        } catch { self.error = error.localizedDescription }
    }

    /// Read pending cards. A failure keeps the old cards and shows no error: the poll runs on its own.
    public func loadInbox() async {
        guard let cards = try? await engine.inboxList() else { return }
        if cards != inboxCards { inboxCards = cards }
    }

    public func answer(_ card: InboxCard, _ choice: String) async {
        await resolve(card) { try await self.engine.inboxAnswer(card.id, choice) }
    }

    public func later(_ card: InboxCard) async {
        await resolve(card) { try await self.engine.inboxLater(card.id) }
    }

    /// Kai's message becomes a normal Kai line. A good result drops the card; a refusal keeps
    /// the list in step with the engine by reloading it.
    private func resolve(_ card: InboxCard, _ call: () async throws -> InboxReply) async {
        guard !inboxBusy.contains(card.id) else { return }
        inboxBusy.insert(card.id)
        defer { inboxBusy.remove(card.id) }
        do {
            let r = try await call()
            if !r.message.isEmpty { append(.kai, r.ok ? .note : .failure, r.message) }
            if r.ok { inboxCards.removeAll { $0.id == card.id } } else { await loadInbox() }
        } catch { self.error = error.localizedDescription }
    }

    public func talkTo(_ project: String) {
        mode = .oneOnOne
        oneOnOneProject = project
        seat([project])
    }

    /// Handle a banner click: seat that manager, mark asks seen, ask the reply box for focus.
    public func open(_ link: RoomLink) async {
        switch link {
        case .project(let name):
            if !managers.contains(where: { $0.project == name }) { await refresh() }
            if managers.contains(where: { $0.project == name }) {
                talkTo(name)
            } else {
                error = "Unknown manager: \(name)"
            }
            await ackAsks()
        case .room:
            await ackAsks()
            await refresh()
        }
        focusTick += 1
    }
}
