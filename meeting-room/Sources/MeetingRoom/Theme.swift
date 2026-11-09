import SwiftUI
import AppKit
import Combine

/// Dark glass panel: a dark tint over thin material, a hairline stroke, rounded clip.
public struct GlassCard: ViewModifier {
    public var radius: CGFloat
    public var tint: Double
    public init(radius: CGFloat = 14, tint: Double = 0.42) { self.radius = radius; self.tint = tint }

    public func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background(
                ZStack {
                    shape.fill(.ultraThinMaterial)
                    shape.fill(Color(red: 8 / 255, green: 9 / 255, blue: 16 / 255).opacity(tint))
                }
            )
            .overlay(shape.strokeBorder(Color.white.opacity(0.09), lineWidth: 1))
            .clipShape(shape)
    }
}

public extension View {
    func glass(radius: CGFloat = 14, tint: Double = 0.42) -> some View { modifier(GlassCard(radius: radius, tint: tint)) }
}

/// Shared text colours and accents for the room.
enum Palette {
    static let text = Color.white.opacity(0.92)
    static let secondary = Color.white.opacity(0.6)
    static let accent = Color(red: 120 / 255, green: 110 / 255, blue: 255 / 255)
}

/// Whether the room's window is key-or-main and actually on screen.
/// Minimised or fully covered windows count as not visible.
@MainActor
public final class WindowActivity: ObservableObject {
    @Published public private(set) var isActive = false
    @Published public private(set) var isVisible = false
    private var cancellables = Set<AnyCancellable>()
    private weak var window: NSWindow?

    public init() {}

    func attach(_ w: NSWindow?) {
        guard w !== window else { return }
        window = w
        cancellables.removeAll()
        guard let w else { update(); return }
        let names: [Notification.Name] = [
            NSWindow.didChangeOcclusionStateNotification, NSWindow.didMiniaturizeNotification,
            NSWindow.didDeminiaturizeNotification, NSWindow.didBecomeKeyNotification,
            NSWindow.didResignKeyNotification, NSWindow.didBecomeMainNotification,
            NSWindow.didResignMainNotification,
        ]
        for n in names {
            NotificationCenter.default.publisher(for: n, object: w)
                .receive(on: RunLoop.main)
                .sink { [weak self] _ in self?.update() }
                .store(in: &cancellables)
        }
        update()
    }

    private func update() {
        let a = (window?.isKeyWindow ?? false) || (window?.isMainWindow ?? false)
        let v = window.map { $0.occlusionState.contains(.visible) && !$0.isMiniaturized } ?? false
        if a != isActive { isActive = a }
        if v != isVisible { isVisible = v }
    }

    public func shouldAnimate(reduceMotion: Bool) -> Bool {
        AuroraClock.shouldAnimate(isActive: isActive, isVisible: isVisible, reduceMotion: reduceMotion)
    }
}

/// Hands the hosting window to a `WindowActivity`.
struct WindowReader: NSViewRepresentable {
    let activity: WindowActivity
    func makeNSView(context: Context) -> NSView { Probe(activity) }
    func updateNSView(_ v: NSView, context: Context) {}

    final class Probe: NSView {
        let activity: WindowActivity
        init(_ a: WindowActivity) { activity = a; super.init(frame: .zero) }
        required init?(coder: NSCoder) { fatalError() }
        override func viewDidMoveToWindow() {
            let w = window
            Task { @MainActor [activity] in activity.attach(w) }
        }
    }
}
