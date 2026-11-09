import SwiftUI

/// One seat: character, name, speech bubble. Light idle bob; stale managers sleep.
struct SeatView: View {
    let manager: Manager
    let bubble: String?
    let selected: Bool
    let onTap: () -> Void
    @State private var bob = false
    @State private var showFull = false

    private func bubbleBody(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 11))
            .lineLimit(6)
            .multilineTextAlignment(.leading)
            .textSelection(.enabled)
            .padding(8)
            .frame(maxWidth: 170, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color.secondary.opacity(0.3)))
    }

    var body: some View {
        VStack(spacing: 4) {
            if let bubble, !bubble.isEmpty {
                if ReplyText.needsExpand(bubble) {
                    Button { showFull = true } label: { bubbleBody(bubble) }
                        .buttonStyle(.plain)
                        .popover(isPresented: $showFull) {
                            ScrollView {
                                Text(bubble).font(.system(size: 12)).textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading).padding(12)
                            }
                            .frame(width: 420).frame(maxHeight: 320)
                        }
                } else {
                    bubbleBody(bubble)
                }
            }
            ZStack(alignment: .topTrailing) {
                Text(manager.character).font(.system(size: 40))
                    .opacity(manager.isStale ? 0.45 : 1)
                    .offset(y: manager.isStale ? 0 : (bob ? -3 : 3))
                if manager.isStale { Text("💤").font(.system(size: 16)).offset(x: 12, y: -6) }
                if manager.isAsking { Circle().fill(.orange).frame(width: 10, height: 10).offset(x: 6, y: 2) }
            }
            Text(manager.project).font(.system(size: 11, weight: .medium)).lineLimit(1)
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 10).fill(selected ? Color.accentColor.opacity(0.18) : .clear))
        .contentShape(Rectangle())
        .onTapGesture(perform: onTap)
        .onAppear {
            guard !manager.isStale else { return }
            withAnimation(.easeInOut(duration: 1.6 + Double(abs(manager.project.hashValue) % 8) / 10)
                .repeatForever(autoreverses: true)) { bob = true }
        }
    }
}

struct TableView: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width, h = geo.size.height
            let rx = w * 0.36, ry = h * 0.30
            ZStack {
                Ellipse()
                    .fill(LinearGradient(colors: [Color(red: 0.55, green: 0.38, blue: 0.24), Color(red: 0.40, green: 0.27, blue: 0.17)],
                                         startPoint: .top, endPoint: .bottom))
                    .frame(width: rx * 2 - 120, height: ry * 2 - 60)
                    .shadow(radius: 6, y: 3)
                // Kai at the head of the table.
                VStack(spacing: 2) {
                    Text("🪄").font(.system(size: 44))
                    Text("Kai").font(.system(size: 12, weight: .bold))
                    if !vm.kaiNote.isEmpty || !vm.failedKaiActions.isEmpty {
                        let content = VStack(alignment: .leading, spacing: 4) {
                            if !vm.kaiNote.isEmpty {
                                Text(vm.kaiNote).font(.system(size: 11)).textSelection(.enabled)
                            }
                            ForEach(Array(vm.failedKaiActions.enumerated()), id: \.offset) { _, a in
                                Text("✗ \(a.project): \(a.message)")
                                    .font(.system(size: 11)).textSelection(.enabled)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        ViewThatFits(in: .vertical) {
                            content
                            ScrollView { content }
                        }
                        .padding(6).frame(maxWidth: 240).frame(maxHeight: 160)
                        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
                    }
                }
                .frame(maxHeight: .infinity, alignment: .top)
                .padding(.top, 8)
                let seats = vm.seated
                ForEach(Array(seats.enumerated()), id: \.element.project) { i, m in
                    let theta = (-90.0 + 360.0 * Double(i + 1) / Double(seats.count + 1)) * .pi / 180
                    SeatView(manager: m, bubble: vm.bubbles[m.project],
                             selected: vm.mode == .oneOnOne && vm.oneOnOneProject == m.project) {
                        vm.talkTo(m.project)
                    }
                    .position(x: w / 2 + rx * CGFloat(cos(theta)), y: h / 2 + 20 + ry * CGFloat(sin(theta)))
                }
                if vm.offscreenCount > 0 {
                    Text("\(vm.offscreenCount) more managers waiting off screen")
                        .font(.system(size: 10)).foregroundStyle(.secondary)
                        .position(x: w - 120, y: h - 12)
                }
            }
        }
    }
}
