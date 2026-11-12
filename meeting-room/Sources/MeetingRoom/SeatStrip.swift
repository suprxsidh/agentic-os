import SwiftUI

/// What a seat's dot shows. Higher in the list wins.
public enum SeatStatus: Equatable, Sendable {
    case asking, building, finished, stale, idle

    public static func of(_ m: Manager) -> SeatStatus {
        if m.isAsking { return .asking }
        if m.build?.status == "running" { return .building }
        if m.build?.status == "finished" { return .finished }
        if m.isStale { return .stale }
        return .idle
    }

    /// Tooltip for the dot.
    var label: String? {
        switch self {
        case .asking: return "Asking you"
        case .building: return "Building"
        case .finished: return "Build finished"
        case .stale: return "Stale"
        case .idle: return nil
        }
    }

    var dot: Color? {
        switch self {
        case .asking: return .orange
        case .building: return Color(red: 0.35, green: 0.85, blue: 0.5)
        case .finished: return Color(red: 0.7, green: 0.82, blue: 1)
        case .stale: return Color.gray
        case .idle: return nil
        }
    }
}

/// Kai plus the seated managers in one glass card.
struct SeatStrip: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        HStack(spacing: 6) {
            kai
            Rectangle().fill(Color.white.opacity(0.1)).frame(width: 1, height: 44).padding(.horizontal, 6)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    ForEach(vm.seated) { SeatChip(manager: $0, vm: vm) }
                    if vm.offscreenCount > 0 { moreMenu }
                }
                .padding(.vertical, 2)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .frame(maxWidth: .infinity)
        .glass(radius: 14)
    }

    private var kai: some View {
        let selected = vm.mode == .kai
        return Button { vm.mode = .kai; vm.focusTick += 1 } label: {
            VStack(spacing: 4) {
                Text("🪄").font(.system(size: 38))
                    .frame(width: 64, height: 64)
                    .background(
                        Circle().fill(RadialGradient(
                            colors: [Palette.accent.opacity(0.55), Palette.accent.opacity(0.12)],
                            center: .center, startRadius: 2, endRadius: 38))
                    )
                    .overlay(Circle().strokeBorder(Palette.accent.opacity(selected ? 0.95 : 0.35), lineWidth: selected ? 2 : 1))
                    .shadow(color: Palette.accent.opacity(0.55), radius: 10)
                Text("Kai").font(.system(size: 12, weight: .semibold)).foregroundStyle(Palette.text)
            }
            .frame(width: 76)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("Kai")
        .animation(.easeInOut(duration: 0.2), value: selected)
    }

    private var moreMenu: some View {
        Menu {
            ForEach(vm.managers.filter { m in !vm.seatedNames.contains(m.project) }) { m in
                Button("\(m.character) \(m.project)") { vm.talkTo(m.project); vm.focusTick += 1 }
            }
        } label: {
            Text("+\(vm.offscreenCount)")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.text)
                .padding(.horizontal, 12).padding(.vertical, 6)
                .background(Capsule().fill(Color.white.opacity(0.08)))
                .overlay(Capsule().strokeBorder(Color.white.opacity(0.12), lineWidth: 1))
        }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
        .fixedSize()
    }
}

struct SeatChip: View {
    let manager: Manager
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        let status = SeatStatus.of(manager)
        let selected = vm.mode == .oneOnOne && vm.oneOnOneProject == manager.project
        Button { vm.talkTo(manager.project); vm.focusTick += 1 } label: {
            VStack(spacing: 3) {
                ZStack(alignment: .topTrailing) {
                    VStack(spacing: 2) {
                        Text(manager.character).font(.system(size: 30))
                            .frame(width: 50, height: 50)
                            .background(Circle().fill(Color.white.opacity(0.07)))
                            .overlay(Circle().strokeBorder(selected ? Palette.accent : Color.white.opacity(0.1), lineWidth: selected ? 2 : 1))
                            .shadow(color: selected ? Palette.accent.opacity(0.6) : .clear, radius: 8)
                            .opacity(status == .stale ? 0.5 : 1)
                            .help(manager.project)
                        if manager.build?.status == "running" { IndeterminateLine().frame(width: 38, height: 2) }
                        else { Color.clear.frame(width: 38, height: 2) }
                    }
                    if let c = status.dot {
                        Circle().fill(c).frame(width: 10, height: 10)
                            .overlay(Circle().strokeBorder(Color.black.opacity(0.5), lineWidth: 1.5))
                            .offset(x: 1, y: 2)
                            .help(status.label ?? "")
                    }
                }
                Text(manager.project)
                    .font(.system(size: 11)).lineLimit(1)
                    .foregroundStyle(selected ? Palette.text : Palette.secondary)
                    .frame(width: 76)
            }
            .frame(width: 80)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .animation(.easeInOut(duration: 0.2), value: selected)
    }
}

/// A thin bar with a bright segment sliding across. Runs at 12 fps only while the room is
/// visible and active (same rule as the aurora). Otherwise it shows a still bar.
struct IndeterminateLine: View {
    @EnvironmentObject private var activity: WindowActivity
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let animate = activity.shouldAnimateProgress(reduceMotion: reduceMotion)
        TimelineView(.animation(minimumInterval: 1.0 / 12.0, paused: !animate)) { tl in
            let pos = animate ? Self.position(tl.date.timeIntervalSinceReferenceDate) : 0.3
            GeometryReader { g in
                let w = g.size.width
                Capsule().fill(Color.white.opacity(0.12))
                    .overlay(alignment: .leading) {
                        Capsule().fill(Color(red: 0.35, green: 0.85, blue: 0.5))
                            .frame(width: w * 0.4)
                            .offset(x: w * 0.6 * pos)
                    }
                    .clipShape(Capsule())
            }
        }
    }

    /// 0...1 back and forth, eased, one sweep per 1.1 s.
    static func position(_ t: Double) -> Double {
        let ph = (t / 2.2).truncatingRemainder(dividingBy: 1)
        let tri = ph < 0.5 ? ph * 2 : (1 - ph) * 2
        return tri * tri * (3 - 2 * tri)
    }
}
