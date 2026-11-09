import SwiftUI

/// The conversation, newest at the bottom, inside one glass card.
struct ThreadView: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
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
                            MessageRow(message: m, vm: vm)
                                .id(m.id)
                                .transition(.opacity.combined(with: .move(edge: .bottom)))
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
            .onChange(of: vm.thread.count) { _, _ in scroll(proxy) }
            .onChange(of: vm.busy) { _, _ in scroll(proxy) }
            .onAppear { proxy.scrollTo("end", anchor: .bottom) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .glass(radius: 14)
    }

    private func scroll(_ proxy: ScrollViewProxy) {
        withAnimation(.easeInOut(duration: 0.2)) { proxy.scrollTo("end", anchor: .bottom) }
    }
}
