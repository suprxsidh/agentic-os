import SwiftUI

/// One line of glass chips: managers who ask for him, then upcoming deadlines.
struct AskStrip: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        if !vm.asking.isEmpty || !vm.deadlines.isEmpty {
            HStack(spacing: 10) {
                Text("Asking for you")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Palette.secondary)
                    .fixedSize()
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(vm.asking) { m in
                            Button { vm.talkTo(m.project) } label: {
                                Text("\(m.character) \(m.project): \(m.ask)")
                                    .font(.system(size: 12))
                                    .foregroundStyle(Palette.text)
                                    .lineLimit(1)
                                    .padding(.horizontal, 12).padding(.vertical, 6)
                                    .background(Capsule().fill(Color.orange.opacity(0.18)))
                                    .glass(radius: 20)
                            }.buttonStyle(.plain)
                        }
                        ForEach(Array(vm.deadlines.prefix(4).enumerated()), id: \.offset) { _, d in
                            Text("⏰ \(d.project) \(d.line)")
                                .font(.system(size: 12))
                                .foregroundStyle(Palette.text)
                                .lineLimit(1)
                                .padding(.horizontal, 12).padding(.vertical, 6)
                                .background(Capsule().fill(Color.red.opacity(0.14)))
                                .glass(radius: 20)
                        }
                    }
                    .padding(.vertical, 1)
                }
            }
            .transition(.opacity)
        }
    }
}
