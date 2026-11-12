import SwiftUI

/// Pending Kai questions above the thread. No cards: renders nothing, takes no space.
struct InboxCardsView: View {
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        if !vm.inboxCards.isEmpty {
            ScrollView {
                VStack(spacing: 8) {
                    ForEach(vm.inboxCards) { card in
                        InboxCardView(card: card, busy: vm.inboxBusy.contains(card.id),
                                      onAnswer: { key in Task { await vm.answer(card, key) } },
                                      onLater: { Task { await vm.later(card) } })
                    }
                }
                .padding(12)
            }
            .frame(maxHeight: 230)
            .fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct InboxCardView: View {
    let card: InboxCard
    let busy: Bool
    let onAnswer: (String) -> Void
    let onLater: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Text(card.project)
                    .font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.text)
                    .padding(.horizontal, 10).padding(.vertical, 3)
                    .background(Capsule().fill(Palette.accent.opacity(0.35)))
                Spacer()
                if let d = card.deadline, !d.isEmpty {
                    Text("by \(d)").font(.system(size: 11)).foregroundStyle(Palette.secondary)
                }
            }
            Text(card.question)
                .font(.system(size: 13)).foregroundStyle(Palette.text)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                ForEach(card.buttons) { b in
                    Button { onAnswer(b.key) } label: {
                        Text(b.isDefault ? "\(b.key): \(b.label) (default)" : "\(b.key): \(b.label)")
                            .font(.system(size: 12, weight: b.isDefault ? .semibold : .regular)).lineLimit(1)
                    }
                    .buttonStyle(.bordered).controlSize(.small)
                    .tint(b.isDefault ? Palette.accent : nil)
                }
                Spacer()
                if card.later {
                    Button("later", action: onLater)
                        .buttonStyle(.plain).font(.system(size: 11)).foregroundStyle(Palette.secondary)
                }
            }
            .disabled(busy)
            .opacity(busy ? 0.5 : 1)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 12).fill(Color.white.opacity(0.06)))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.white.opacity(0.12), lineWidth: 1))
    }
}
