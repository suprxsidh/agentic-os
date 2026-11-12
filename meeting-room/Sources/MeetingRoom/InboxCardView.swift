import SwiftUI

/// Pending Kai questions above the thread. One card shows at a time (the most urgent); the rest
/// fold into one "+N more waiting" line. No cards: renders nothing, takes no space.
struct InboxCardsView: View {
    @ObservedObject var vm: RoomViewModel
    /// The most height this block may take, so the thread keeps the rest of the panel.
    var maxHeight: CGFloat = 230
    @State private var expanded = false

    /// What shows now: the cards, and the fold line text (nil when nothing is folded).
    static func plan(_ cards: [InboxCard], expanded: Bool) -> (shown: [InboxCard], line: String?) {
        let sorted = InboxOrder.sorted(cards)
        guard sorted.count > 1 else { return (sorted, nil) }
        if expanded { return (sorted, "show less") }
        return (Array(sorted.prefix(1)), "+\(sorted.count - 1) more waiting")
    }

    var body: some View {
        if !vm.inboxCards.isEmpty {
            let plan = Self.plan(vm.inboxCards, expanded: expanded)
            VStack(spacing: 6) {
                ScrollView {
                    VStack(spacing: 8) {
                        ForEach(plan.shown) { card in
                            InboxCardView(card: card, busy: vm.inboxBusy.contains(card.id),
                                          onAnswer: { key in Task { await vm.answer(card, key) } },
                                          onLater: { Task { await vm.later(card) } })
                                .probe("card.\(card.id)")
                        }
                    }
                }
                .frame(maxHeight: max(60, maxHeight - (plan.line == nil ? 0 : 28)))
                .fixedSize(horizontal: false, vertical: true)
                if let line = plan.line {
                    Button { withAnimation(.easeInOut(duration: 0.2)) { expanded.toggle() } } label: {
                        Text(line).font(.system(size: 12, weight: .medium)).foregroundStyle(Palette.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .probe("moreLine")
                }
            }
            .padding(.horizontal, 12).padding(.vertical, 8)
            .frame(maxHeight: maxHeight)
            .onChange(of: vm.inboxCards.count) { _, n in if n <= 1 { expanded = false } }
        }
    }
}

struct InboxCardView: View {
    let card: InboxCard
    let busy: Bool
    let onAnswer: (String) -> Void
    let onLater: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text(card.project)
                    .font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.text)
                    .lineLimit(1)
                    .padding(.horizontal, 10).padding(.vertical, 3)
                    .background(Capsule().fill(Palette.accent.opacity(0.35)))
                Spacer(minLength: 8)
                Text(Deadline.friendly(card.deadline)).font(.system(size: 11)).foregroundStyle(Palette.secondary)
                    .lineLimit(1).fixedSize()
            }
            Text(card.question)
                .font(.system(size: 13)).foregroundStyle(Palette.text)
                .fixedSize(horizontal: false, vertical: true)
            FlowLayout(spacing: 8, lineSpacing: 6) {
                ForEach(card.buttons) { b in
                    Button { onAnswer(b.key) } label: {
                        Text(b.isDefault ? "\(b.key): \(b.label) (default)" : "\(b.key): \(b.label)")
                            .font(.system(size: 12, weight: b.isDefault ? .semibold : .regular)).lineLimit(2)
                    }
                    .buttonStyle(.bordered).controlSize(.small)
                    .tint(b.isDefault ? Palette.accent : nil)
                }
                if card.later {
                    Button("later", action: onLater)
                        .buttonStyle(.plain).font(.system(size: 11)).foregroundStyle(Palette.secondary)
                }
            }
            .disabled(busy)
            .opacity(busy ? 0.5 : 1)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 12).fill(Color.white.opacity(0.06)))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.white.opacity(0.12), lineWidth: 1))
    }
}
