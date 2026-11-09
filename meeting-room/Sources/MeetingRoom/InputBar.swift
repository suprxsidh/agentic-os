import SwiftUI

struct InputBar: View {
    @ObservedObject var vm: RoomViewModel
    @FocusState private var inputFocused: Bool

    var body: some View {
        VStack(spacing: 8) {
            if let e = vm.error {
                Text(e).font(.system(size: 12)).foregroundStyle(Color(red: 1, green: 0.55, blue: 0.55))
                    .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
            }
            if vm.mode == .oneOnOne, let p = vm.oneOnOneProject, let b = vm.managers.first(where: { $0.project == p })?.build {
                BuildStrip(project: p, build: b, vm: vm)
            }
            HStack(spacing: 10) {
                Picker("", selection: $vm.mode) {
                    ForEach(InputMode.allCases) { Text($0.rawValue).tag($0) }
                }.pickerStyle(.segmented).frame(width: 260).labelsHidden()
                if vm.mode == .oneOnOne {
                    Picker("", selection: $vm.oneOnOneProject) {
                        Text("Pick a seat").tag(String?.none)
                        ForEach(vm.seated) { Text("\($0.character) \($0.project)").tag(String?.some($0.project)) }
                        Divider()
                        ForEach(vm.managers.filter { m in !vm.seatedNames.contains(m.project) }) {
                            Text("\($0.character) \($0.project)").tag(String?.some($0.project))
                        }
                    }.frame(width: 170).labelsHidden()
                }
                TextField(placeholder, text: $vm.input)
                    .textFieldStyle(.plain)
                    .font(.system(size: 14))
                    .foregroundStyle(Palette.text)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(Capsule().fill(Color.white.opacity(0.07)))
                    .overlay(Capsule().strokeBorder(Color.white.opacity(inputFocused ? 0.3 : 0.12), lineWidth: 1))
                    .focused($inputFocused)
                    .onSubmit { Task { await vm.submit() } }
                if vm.busy { ProgressView().controlSize(.small) }
                Button("Send") { Task { await vm.submit() } }
                    .buttonStyle(.borderedProminent).tint(Palette.accent)
                    .keyboardShortcut(.return, modifiers: [])
                    .disabled(vm.busy)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity)
        .glass(radius: 14)
        .onChange(of: vm.focusTick) { _, _ in inputFocused = true }
        .onAppear { inputFocused = true }
    }

    var placeholder: String {
        switch vm.mode {
        case .everyone: return "Ask everyone at the table"
        case .kai: return "Tell Kai. She picks who answers"
        case .oneOnOne: return "Talk to one manager"
        }
    }
}

/// A glass chip about a manager's build job, pinned above the input.
struct BuildStrip: View {
    let project: String
    let build: BuildInfo
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: build.status == "running" ? "hammer.fill" : build.status == "failed" ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                .font(.system(size: 11))
                .foregroundStyle(build.status == "failed" ? Color.orange : Color(red: 0.45, green: 0.88, blue: 0.6))
            Text("Build: \(String(build.request.prefix(80))), \(build.status)").lineLimit(2).textSelection(.enabled)
            if build.status == "running" {
                Button("Stop") { Task { await vm.stopBuild(project) } }.buttonStyle(.bordered).controlSize(.small)
                    .disabled(vm.stopping.contains(project))
            } else if build.status == "finished" {
                Text("Say ready when you are happy.").foregroundStyle(Palette.secondary)
            } else if build.status == "failed" {
                Text("Build failed. Dismiss it, or say done only after you check it.").foregroundStyle(Palette.secondary)
                Button("Dismiss") { Task { await vm.stopBuild(project) } }.buttonStyle(.bordered).controlSize(.small)
                    .disabled(vm.stopping.contains(project))
            }
            if let r = vm.greenResults[project], !r.isEmpty { Text(r).foregroundStyle(Palette.secondary).textSelection(.enabled) }
            Spacer(minLength: 0)
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.text)
        .padding(.horizontal, 12).padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Capsule(style: .continuous).fill(Color.white.opacity(0.06)))
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.white.opacity(0.1), lineWidth: 1))
    }
}
