import SwiftUI

/// Kai's ranked list with Yes / Stop per manager.
struct RankedView: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        if !vm.ranked.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text("Kai ranked these. Green-light one?").font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary)
                ForEach(Array(vm.ranked.enumerated()), id: \.element) { i, p in
                    HStack {
                        Text("\(i + 1). \(p)").font(.system(size: 12, weight: .medium))
                        Text(vm.bubbles[p] ?? "").font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(3).textSelection(.enabled)
                        Spacer()
                        if let r = vm.greenResults[p] { Text(r).font(.system(size: 11)).foregroundStyle(.secondary) }
                        Button("Yes") { Task { await vm.green(p, "yes") } }
                        Button("Stop") { Task { await vm.green(p, "stop") } }
                    }
                }
            }
            .padding(10)
            .background(RoundedRectangle(cornerRadius: 10).fill(Color.green.opacity(0.08)))
            .padding(.horizontal, 12)
        }
    }
}
