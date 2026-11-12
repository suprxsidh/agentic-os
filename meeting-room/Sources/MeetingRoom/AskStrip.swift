import SwiftUI

/// Glass chips: managers who ask for him, then upcoming deadlines. Chips wrap to more lines
/// instead of running off the edge; a very long chip is cut with "..." (full text on hover).
struct AskStrip: View {
    @ObservedObject var vm: RoomViewModel
    static let maxAsks = 4

    var body: some View {
        if !vm.asking.isEmpty || !vm.deadlines.isEmpty {
            HStack(alignment: .top, spacing: 10) {
                Text("Asking for you")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Palette.secondary)
                    .fixedSize()
                    .padding(.top, 8)
                FlowLayout(spacing: 8, lineSpacing: 6) {
                    ForEach(Array(vm.asking.prefix(Self.maxAsks))) { m in
                        Button { vm.talkTo(m.project) } label: {
                            chip("\(m.character) \(m.project): \(m.ask)", Color.orange.opacity(0.18), "chip.ask.\(m.project)")
                        }.buttonStyle(.plain)
                    }
                    if vm.asking.count > Self.maxAsks {
                        chip("+\(vm.asking.count - Self.maxAsks) more", Color.orange.opacity(0.1), "chip.more")
                    }
                    ForEach(Array(vm.deadlines.prefix(4).enumerated()), id: \.offset) { i, d in
                        chip("⏰ \(d.project) \(d.line)", Color.red.opacity(0.14), "chip.dl.\(i)")
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .probe("chips")
            }
            .transition(.opacity)
        }
    }

    private func chip(_ text: String, _ fill: Color, _ name: String) -> some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundStyle(Palette.text)
            .lineLimit(1)
            .truncationMode(.tail)
            .padding(.horizontal, 12).padding(.vertical, 6)
            .frame(maxWidth: 380, alignment: .leading)
            .background(Capsule().fill(fill))
            .flatGlass(radius: 20)
            .help(text)
            .probe(name)
    }
}
