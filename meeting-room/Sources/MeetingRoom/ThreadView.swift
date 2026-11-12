import SwiftUI

/// The conversation, newest at the bottom, inside one glass card.
struct ThreadView: View {
    @ObservedObject var vm: RoomViewModel
    /// Most of the panel the pending cards may use.
    static let cardShare: CGFloat = 0.4

    var body: some View {
        GeometryReader { geo in
            VStack(spacing: 0) {
                // Cards never take more than 40% of the panel: the thread and evening card keep 60%.
                InboxCardsView(vm: vm, maxHeight: geo.size.height * Self.cardShare)
                conversation.probe("conversation")
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .glass(radius: 14, tint: 0.28)
    }

    private var conversation: some View {
        ScrollViewReader { proxy in
            ScrollView {
                if vm.thread.isEmpty && !vm.busy {
                    Text("Ask Kai, or click a seat to talk to a manager.")
                        .font(.system(size: 14)).foregroundStyle(Palette.secondary)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity, minHeight: 200)
                        .padding(.top, 60)
                } else {
                    LazyVStack(alignment: .leading, spacing: 14) {
                        ForEach(vm.thread) { m in
                            MessageRow(
                                message: m,
                                avatar: avatar(for: m),
                                isNewestGreenLight: m.id == vm.newestGreenLightID,
                                characters: vm.characters,
                                greenResults: vm.greenResults,
                                greening: vm.greening,
                                onGreen: { p, w in Task { await vm.green(p, w) } },
                                isNewestFailure: m.id == vm.newestFailureID,
                                busy: vm.busy,
                                onRetry: { Task { await vm.retry(m) } })
                                .id(m.id)
                                .transition(.opacity.combined(with: .move(edge: .bottom)))
                            if !m.choices.isEmpty { choiceRow(m) }
                        }
                        if vm.busy {
                            Text("…").font(.system(size: 22, weight: .bold)).foregroundStyle(Palette.secondary)
                                .padding(.leading, 42).id("typing")
                        }
                        Color.clear.frame(height: 1).id("end")
                    }
                    .padding(16)
                    .animation(.easeInOut(duration: 0.2), value: vm.thread.count)
                }
            }
            .onChange(of: vm.thread.last?.id) { _, _ in scroll(proxy) }
            .onChange(of: vm.busy) { _, _ in scroll(proxy) }
            .onAppear { proxy.scrollTo("end", anchor: .bottom) }
        }
        .mask(
            VStack(spacing: 0) {
                LinearGradient(colors: [.clear, .black], startPoint: .top, endPoint: .bottom).frame(height: 12)
                Rectangle()
            }
        )
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    /// Quick replies under a walk-through question. Only the newest row is live.
    private func choiceRow(_ m: ThreadMessage) -> some View {
        let live = m.id == vm.newestChoicesID && !vm.busy
        return HStack(spacing: 8) {
            ForEach(m.choices, id: \.self) { word in
                Button(word) { Task { await vm.quickReply(word) } }
                    .buttonStyle(.bordered).controlSize(.small)
                    .disabled(!live)
            }
        }
        .padding(.leading, 42)
        .opacity(live ? 1 : 0.4)
    }

    private func avatar(for m: ThreadMessage) -> String {
        if case .manager(let p) = m.speaker { return vm.characters[p] ?? "🙂" }
        return "🪄"
    }

    private func scroll(_ proxy: ScrollViewProxy) {
        withAnimation(.easeInOut(duration: 0.2)) { proxy.scrollTo("end", anchor: .bottom) }
    }
}
