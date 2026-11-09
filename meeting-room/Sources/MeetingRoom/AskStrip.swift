import SwiftUI

struct AskStrip: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        HStack(spacing: 10) {
            Text("Asking for you").font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary)
            if vm.asking.isEmpty {
                Text("nobody").font(.system(size: 11)).foregroundStyle(.tertiary)
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(vm.asking) { m in
                        Button { vm.talkTo(m.project) } label: {
                            Text("\(m.character) \(m.project): \(m.ask)").font(.system(size: 11)).lineLimit(1).textSelection(.enabled)
                                .padding(.horizontal, 8).padding(.vertical, 4)
                                .background(Capsule().fill(Color.orange.opacity(0.2)))
                        }.buttonStyle(.plain)
                    }
                    ForEach(Array(vm.deadlines.prefix(4).enumerated()), id: \.offset) { _, d in
                        Text("⏰ \(d.project) \(d.line)").font(.system(size: 11)).lineLimit(1).textSelection(.enabled)
                            .padding(.horizontal, 8).padding(.vertical, 4)
                            .background(Capsule().fill(Color.red.opacity(0.15)))
                    }
                }
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 8)
        .background(Color(nsColor: .windowBackgroundColor))
    }
}
