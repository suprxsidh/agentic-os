import SwiftUI

/// One message in the thread. Text is selectable and never cut.
/// Takes plain values and closures, so it does not redraw for unrelated model changes.
struct MessageRow: View {
    let message: ThreadMessage
    let avatar: String
    let isNewestGreenLight: Bool
    let characters: [String: String]
    let greenResults: [String: String]
    let greening: Set<String>
    let onGreen: (String, String) -> Void
    var isNewestFailure = false
    var busy = false
    var onRetry: (String) -> Void = { _ in }

    private static let green = Color(red: 0.25, green: 0.7, blue: 0.4)

    var body: some View {
        switch message.speaker {
        case .you:
            HStack {
                Spacer(minLength: 80)
                Text(message.text)
                    .font(.system(size: 13)).lineSpacing(2).foregroundStyle(Palette.text)
                    .textSelection(.enabled)
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Palette.accent.opacity(0.35)))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Palette.accent.opacity(0.35), lineWidth: 1))
                    .frame(maxWidth: 600, alignment: .trailing)
            }
        case .kai, .manager, .system:
            if message.kind == .greenLight {
                HStack(alignment: .top, spacing: 8) {
                    Color.clear.frame(width: 30, height: 1)
                    VStack(alignment: .leading, spacing: 6) {
                        Text(message.text).font(.system(size: 11, weight: .semibold)).foregroundStyle(Palette.secondary).padding(.leading, 4)
                        greenCard
                    }
                    Spacer(minLength: 0)
                }
            } else if message.kind == .failure {
                HStack(alignment: .top, spacing: 8) {
                    avatarView
                    VStack(alignment: .leading, spacing: 4) {
                        name
                        Text(message.text)
                            .font(.system(size: 12)).foregroundStyle(Color(red: 1, green: 0.7, blue: 0.7))
                            .textSelection(.enabled)
                            .padding(.horizontal, 12).padding(.vertical, 7)
                            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.red.opacity(0.18)))
                            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.red.opacity(0.3), lineWidth: 1))
                        if let retry = message.retryText {
                            Button("Retry") { onRetry(retry) }
                                .buttonStyle(.bordered).controlSize(.small)
                                .disabled(!isNewestFailure || busy)
                                .padding(.leading, 4)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .opacity(message.retryText == nil || isNewestFailure ? 1 : 0.5)
            } else {
                HStack(alignment: .top, spacing: 8) {
                    avatarView
                    VStack(alignment: .leading, spacing: 4) {
                        name
                        Text(message.text)
                            .font(.system(size: 13)).lineSpacing(2).foregroundStyle(Palette.text)
                            .textSelection(.enabled)
                            .padding(.horizontal, 14).padding(.vertical, 10)
                            .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .fill(message.kind == .note ? Color(red: 1, green: 0.78, blue: 0.5).opacity(0.14) : Color(red: 8 / 255, green: 9 / 255, blue: 16 / 255).opacity(0.40)))
                            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.white.opacity(0.08), lineWidth: 1))
                            .frame(maxWidth: 600, alignment: .leading)
                    }
                    Spacer(minLength: 80)
                }
            }
        }
    }

    private var avatarView: some View {
        Text(avatar).font(.system(size: 24)).frame(width: 30, height: 30)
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
            ForEach(message.ranked, id: \.self) { p in
                let live = isNewestGreenLight && !greening.contains(p)
                HStack(spacing: 8) {
                    Text("\(characters[p] ?? "🙂") \(p)").font(.system(size: 13, weight: .medium)).foregroundStyle(Palette.text)
                    Button("Yes") { onGreen(p, "yes") }
                        .buttonStyle(.borderedProminent).tint(Self.green).controlSize(.small)
                        .disabled(!live)
                    Button("Stop") { onGreen(p, "stop") }
                        .buttonStyle(.bordered).controlSize(.small)
                        .disabled(!live)
                    if let r = greenResults[p], !r.isEmpty {
                        Text(r).font(.system(size: 12)).foregroundStyle(Palette.secondary).textSelection(.enabled)
                    }
                }
                .opacity(isNewestGreenLight ? 1 : 0.5)
            }
        }
        .padding(12)
        .frame(maxWidth: 600, alignment: .leading)
        .glass(radius: 14)
    }
}
