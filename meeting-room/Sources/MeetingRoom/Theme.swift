import SwiftUI

/// Dark glass panel: a dark tint over thin material, a hairline stroke, rounded clip.
public struct GlassCard: ViewModifier {
    public var radius: CGFloat
    public init(radius: CGFloat = 14) { self.radius = radius }

    public func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background(
                ZStack {
                    shape.fill(.ultraThinMaterial)
                    shape.fill(Color(red: 8 / 255, green: 9 / 255, blue: 16 / 255).opacity(0.42))
                }
            )
            .overlay(shape.strokeBorder(Color.white.opacity(0.09), lineWidth: 1))
            .clipShape(shape)
    }
}

public extension View {
    func glass(radius: CGFloat = 14) -> some View { modifier(GlassCard(radius: radius)) }
}

/// Shared text colours and accents for the room.
enum Palette {
    static let text = Color.white.opacity(0.92)
    static let secondary = Color.white.opacity(0.6)
    static let accent = Color(red: 120 / 255, green: 110 / 255, blue: 255 / 255)
}
