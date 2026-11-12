import SwiftUI

/// Reports a view's frame (in the room's coordinate space) under a name, so tests can check layout.
struct ProbeKey: PreferenceKey {
    static let defaultValue: [String: CGRect] = [:]
    static func reduce(value: inout [String: CGRect], nextValue: () -> [String: CGRect]) {
        value.merge(nextValue()) { _, new in new }
    }
}

extension View {
    func probe(_ name: String) -> some View {
        background(GeometryReader { g in
            Color.clear.preference(key: ProbeKey.self, value: [name: g.frame(in: .named("room"))])
        })
    }
}
