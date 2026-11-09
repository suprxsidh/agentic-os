import Foundation

/// A `kairoom://` link from a banner click.
public enum RoomLink: Equatable {
    case project(String)
    case room

    /// Reads the raw text so project names keep their capitals (URL hosts are lowercased).
    public static func parse(_ s: String) -> RoomLink? {
        let prefix = "kairoom://"
        guard s.count >= prefix.count, s.prefix(prefix.count).lowercased() == prefix else { return nil }
        let rest = s.dropFirst(prefix.count)
        let raw = String(rest.prefix { $0 != "/" && $0 != "?" && $0 != "#" })
        guard !raw.isEmpty, let name = raw.removingPercentEncoding, !name.isEmpty else { return nil }
        return name == "room" ? .room : .project(name)
    }
}
