import Foundation

/// Turns the engine's raw deadline stamp ("2026-11-12T20:30:00", local time) into words.
public enum Deadline {
    /// Parsed deadline. `hasTime` is false for a bare date.
    public struct Parsed: Equatable, Sendable { public let date: Date; public let hasTime: Bool }

    public static func parse(_ raw: String?, calendar: Calendar = .current) -> Parsed? {
        guard let s = raw?.trimmingCharacters(in: .whitespaces), !s.isEmpty else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        for (fmt, hasTime) in [("yyyy-MM-dd'T'HH:mm:ss", true), ("yyyy-MM-dd'T'HH:mm", true),
                               ("yyyy-MM-dd HH:mm:ss", true), ("yyyy-MM-dd HH:mm", true), ("yyyy-MM-dd", false)] {
            f.dateFormat = fmt
            if let d = f.date(from: s) { return Parsed(date: d, hasTime: hasTime) }
        }
        // A stamp with a zone ("...Z", "...+05:30") names a real instant; show it in local time.
        let iso = ISO8601DateFormatter()
        for opts: ISO8601DateFormatter.Options in [[.withInternetDateTime], [.withInternetDateTime, .withFractionalSeconds]] {
            iso.formatOptions = opts
            if let d = iso.date(from: s) { return Parsed(date: d, hasTime: true) }
        }
        return nil
    }

    /// "tonight 20:30", "tomorrow 09:00", "Thu 22:00", "Dec 3 18:00", "overdue", or "no rush".
    public static func friendly(_ raw: String?, now: Date = Date(), calendar: Calendar = .current,
                                locale: Locale = .current) -> String {
        guard let p = parse(raw, calendar: calendar) else { return "no rush" }
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: now),
                                           to: calendar.startOfDay(for: p.date)).day ?? 0
        if days < 0 || (days == 0 && p.hasTime && p.date < now) { return "overdue" }
        let time = p.hasTime ? " " + format(p.date, template: "jm", calendar: calendar, locale: locale) : ""
        switch days {
        case 0:
            let evening = p.hasTime && calendar.component(.hour, from: p.date) >= 17
            return (evening ? "tonight" : "today") + time
        case 1: return "tomorrow" + time
        case 2...6: return format(p.date, template: "EEE", calendar: calendar, locale: locale) + time
        default: return format(p.date, template: "MMMd", calendar: calendar, locale: locale) + time
        }
    }

    private static func format(_ d: Date, template: String, calendar: Calendar, locale: Locale) -> String {
        let f = DateFormatter()
        f.locale = locale; f.calendar = calendar; f.timeZone = calendar.timeZone
        f.dateFormat = DateFormatter.dateFormat(fromTemplate: template, options: 0, locale: locale)
        return f.string(from: d)
    }
}

/// Which card Kai asks about first.
public enum InboxOrder {
    static func isBig(_ c: InboxCard) -> Bool { ["big", "l", "large"].contains(c.size.lowercased()) }

    /// Big items before small, earliest deadline first (none last), then the engine's order.
    public static func sorted(_ cards: [InboxCard], calendar: Calendar = .current) -> [InboxCard] {
        cards.enumerated().sorted { a, b in
            let (x, y) = (a.element, b.element)
            if isBig(x) != isBig(y) { return isBig(x) }
            let dx = Deadline.parse(x.deadline, calendar: calendar)?.date, dy = Deadline.parse(y.deadline, calendar: calendar)?.date
            if dx != dy {
                guard let dx else { return false }
                guard let dy else { return true }
                return dx < dy
            }
            return a.offset < b.offset
        }.map(\.element)
    }
}
