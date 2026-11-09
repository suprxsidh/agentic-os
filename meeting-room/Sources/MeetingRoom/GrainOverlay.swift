import AppKit
import SwiftUI

enum GrainTile {
    static let side = 128

    /// One grayscale noise tile. Deterministic seed so the grain never shifts between launches.
    static func make(side: Int = GrainTile.side) -> CGImage? {
        var rng = SplitMix(seed: 0x4B41_4952)
        var px = [UInt8](repeating: 0, count: side * side)
        for i in px.indices { px[i] = UInt8(truncatingIfNeeded: rng.next() >> 56) }
        guard let provider = CGDataProvider(data: Data(px) as CFData) else { return nil }
        return CGImage(width: side, height: side, bitsPerComponent: 8, bitsPerPixel: 8,
                       bytesPerRow: side, space: CGColorSpaceCreateDeviceGray(),
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue),
                       provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
    }

    struct SplitMix {
        var s: UInt64
        init(seed: UInt64) { s = seed }
        mutating func next() -> UInt64 {
            s &+= 0x9E37_79B9_7F4A_7C15
            var z = s
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return z ^ (z >> 31)
        }
    }

    static let image: Image? = make().map {
        Image(decorative: $0, scale: 1)
    }
}

/// Static film grain: one small cached tile, tiled, faint, never catches clicks.
public struct GrainOverlay: View {
    public init() {}
    public var body: some View {
        Group {
            if let img = GrainTile.image {
                Rectangle().fill(ImagePaint(image: img, scale: 1))
            } else {
                Color.clear
            }
        }
        .opacity(0.05)
        .blendMode(.plusLighter)
        .allowsHitTesting(false)
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }
}
