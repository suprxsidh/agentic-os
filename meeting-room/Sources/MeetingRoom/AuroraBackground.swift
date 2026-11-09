import SwiftUI

public enum AuroraClock {
    /// Animate only while the window is key-or-main, on screen, and Reduce Motion is off.
    public static func shouldAnimate(isActive: Bool, isVisible: Bool, reduceMotion: Bool) -> Bool {
        isActive && isVisible && !reduceMotion
    }

    /// Keeps the drift time. Frozen while paused, and resumes from where it stopped.
    final class Time {
        private var virtual = 0.0
        private var lastReal: Double?
        func now(_ real: Double, animate: Bool) -> Double {
            if animate {
                if let l = lastReal { virtual += min(max(real - l, 0), 0.25) }
                lastReal = real
            } else {
                lastReal = nil
            }
            return virtual
        }
    }
}

/// Near-black base with three slow, soft colour blobs. One Canvas, 12 fps, paused when idle.
public struct AuroraBackground: View {
    @EnvironmentObject private var activity: WindowActivity
    @State private var time = AuroraClock.Time()
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    public init() {}

    struct Blob {
        let rgb: (Double, Double, Double)
        let alpha: Double
        let cx: Double, cy: Double      // centre, 0...1
        let ax: Double, ay: Double      // drift amplitude, fraction of size
        let fx: Double, fy: Double      // radians per second
        let phase: Double
        let radius: Double              // fraction of the longer side
    }

    static let blobs: [Blob] = [
        Blob(rgb: (80, 200, 170), alpha: 0.45, cx: 0.25, cy: 0.30, ax: 0.18, ay: 0.12, fx: 0.050, fy: 0.037, phase: 0.0, radius: 0.60),
        Blob(rgb: (120, 110, 255), alpha: 0.55, cx: 0.75, cy: 0.35, ax: 0.15, ay: 0.16, fx: 0.041, fy: 0.058, phase: 2.1, radius: 0.65),
        Blob(rgb: (255, 120, 170), alpha: 0.35, cx: 0.50, cy: 0.85, ax: 0.20, ay: 0.10, fx: 0.033, fy: 0.047, phase: 4.2, radius: 0.55),
    ]

    private var animate: Bool {
        activity.shouldAnimate(reduceMotion: reduceMotion)
    }

    public var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 12.0, paused: !animate)) { tl in
            let t = time.now(tl.date.timeIntervalSinceReferenceDate, animate: animate)
            Canvas { ctx, size in
                ctx.fill(Path(CGRect(origin: .zero, size: size)),
                         with: .color(Color(red: 1 / 255, green: 1 / 255, blue: 3 / 255)))
                let side = max(size.width, size.height)
                for b in Self.blobs {
                    let x = (b.cx + b.ax * sin(t * b.fx * 2 * .pi + b.phase)) * size.width
                    let y = (b.cy + b.ay * cos(t * b.fy * 2 * .pi + b.phase)) * size.height
                    let r = side * b.radius
                    let c = Color(red: b.rgb.0 / 255, green: b.rgb.1 / 255, blue: b.rgb.2 / 255)
                    let g = Gradient(stops: [
                        .init(color: c.opacity(b.alpha), location: 0),
                        .init(color: c.opacity(b.alpha * 0.4), location: 0.45),
                        .init(color: c.opacity(0), location: 1),
                    ])
                    ctx.fill(Path(ellipseIn: CGRect(x: x - r, y: y - r, width: r * 2, height: r * 2)),
                             with: .radialGradient(g, center: CGPoint(x: x, y: y), startRadius: 0, endRadius: r))
                }
            }
        }
        .drawingGroup(opaque: true)
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }
}
