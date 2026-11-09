import SwiftUI

/// One message in the thread. Text is selectable and never cut.
struct MessageRow: View {
    let message: ThreadMessage
    @ObservedObject var vm: RoomViewModel

    private var manager: Manager? {
        if case .manager(let p) = message.speaker { return vm.managers.first { $0.project == p } }
        return nil
    }

    var body: some View {
        switch message.speaker {
        case .you:
            HStack {
                Spacer(minLength: 80)
                Text(message.text)
                    .font(.system(size: 14)).foregroundStyle(Palette.text)
                    .textSelection(.enabled)
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Palette.accent.opacity(0.35)))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Palette.accent.opacity(0.35), lineWidth: 1))
                    .frame(maxWidth: 560, alignment: .trailing)
            }
        case .kai, .manager, .system:
            if message.kind == .greenLight {
                HStack(alignment: .top, spacing: 8) { avatar; VStack(alignment: .leading, spacing: 4) { name; greenCard }; Spacer(minLength: 0) }
            } else if message.kind == .failure {
                HStack(alignment: .top, spacing: 8) {
                    avatar
                    VStack(alignment: .leading, spacing: 4) {
                        name
                        Text(message.text)
                            .font(.system(size: 12)).foregroundStyle(Color(red: 1, green: 0.7, blue: 0.7))
                            .textSelection(.enabled)
                            .padding(.horizontal, 12).padding(.vertical, 7)
                            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.red.opacity(0.18)))
                            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.red.opacity(0.3), lineWidth: 1))
                    }
                    Spacer(minLength: 0)
                }
            } else {
                HStack(alignment: .top, spacing: 8) {
                    avatar
                    VStack(alignment: .leading, spacing: 4) {
                        name
                        Text(message.text)
                            .font(.system(size: 14)).foregroundStyle(Palette.text)
                            .textSelection(.enabled)
                            .padding(.horizontal, 14).padding(.vertical, 10)
                            .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .fill(message.kind == .note ? Color(red: 1, green: 0.78, blue: 0.5).opacity(0.14) : Color(red: 8 / 255, green: 9 / 255, blue: 16 / 255).opacity(0.55)))
                            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.white.opacity(0.08), lineWidth: 1))
                            .frame(maxWidth: 560, alignment: .leading)
                    }
                    Spacer(minLength: 80)
                }
            }
        }
    }

    private var avatar: some View {
        let e: String = { if case .manager = message.speaker { return manager?.character ?? "🙂" }; return "🪄" }()
        return Text(e).font(.system(size: 24)).frame(width: 30, height: 30)
    }

    private var name: some View {
        let n: String = {
            switch message.speaker {
            case .manager(let p): return p
            case .kai: return "Kai"
            default: return ""
            }
        }()
        return Text(n).font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.secondary).padding(.leading, 4)
    }

    private var greenCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(message.text).font(.system(size: 13)).foregroundStyle(Palette.text).textSelection(.enabled)
            ForEach(message.ranked, id: \.self) { p in
                let m = vm.managers.first { $0.project == p }
                HStack(spacing: 8) {
                    Text("\(m?.character ?? "🙂") \(p)").font(.system(size: 13, weight: .medium)).foregroundStyle(Palette.text)
                    Button("Yes") { Task { await vm.green(p, "yes") } }.controlSize(.small)
                    Button("Stop") { Task { await vm.green(p, "stop") } }.controlSize(.small)
                    if let r = vm.greenResults[p], !r.isEmpty {
                        Text(r).font(.system(size: 12)).foregroundStyle(Palette.secondary).textSelection(.enabled)
                    }
                }
            }
        }
        .padding(12)
        .frame(maxWidth: 560, alignment: .leading)
        .glass(radius: 14)
    }
}
