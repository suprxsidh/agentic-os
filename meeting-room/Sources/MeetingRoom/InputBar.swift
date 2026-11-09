import SwiftUI

struct InputBar: View {
    @ObservedObject var vm: RoomViewModel
    @FocusState private var inputFocused: Bool

    var body: some View {
        VStack(spacing: 6) {
            if let e = vm.error { Text(e).font(.system(size: 11)).foregroundStyle(.red).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
            if vm.mode == .oneOnOne, let p = vm.oneOnOneProject, let b = vm.managers.first(where: { $0.project == p })?.build {
                BuildStrip(project: p, build: b, vm: vm)
            }
            HStack(spacing: 8) {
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
                    }.frame(width: 180).labelsHidden()
                }
                TextField(placeholder, text: $vm.input)
                    .textFieldStyle(.roundedBorder)
                    .focused($inputFocused)
                    .onSubmit { Task { await vm.submit() } }
                if vm.busy { ProgressView().controlSize(.small) }
                Button("Send") { Task { await vm.submit() } }
                    .keyboardShortcut(.return, modifiers: [])
                    .disabled(vm.busy)
            }
        }
        .padding(12)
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

/// One line about a manager's build job.
struct BuildStrip: View {
    let project: String
    let build: BuildInfo
    @ObservedObject var vm: RoomViewModel

    var body: some View {
        HStack(spacing: 8) {
            Text("Build: \(String(build.request.prefix(80))), \(build.status)").lineLimit(1).textSelection(.enabled)
            if build.status == "running" {
                Button("Stop") { Task { await vm.stopBuild(project) } }.controlSize(.small)
                    .disabled(vm.stopping.contains(project))
            } else if build.status == "finished" {
                Text("Say ready when you are happy.").foregroundStyle(.secondary)
            } else if build.status == "failed" {
                Text("Build failed. Dismiss it, or say done only after you check it.").foregroundStyle(.secondary)
                Button("Dismiss") { Task { await vm.stopBuild(project) } }.controlSize(.small)
                    .disabled(vm.stopping.contains(project))
            }
            if let r = vm.greenResults[project], !r.isEmpty { Text(r).foregroundStyle(.secondary).lineLimit(1).textSelection(.enabled) }
        }
        .font(.system(size: 11))
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
