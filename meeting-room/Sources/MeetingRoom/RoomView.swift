import SwiftUI

public struct RoomView: View {
    @ObservedObject var vm: RoomViewModel
    public init(vm: RoomViewModel) { self.vm = vm }

    public var body: some View {
        VStack(spacing: 0) {
            AskStrip(vm: vm)
            Divider()
            TableView(vm: vm)
            RankedView(vm: vm)
            Divider()
            InputBar(vm: vm)
        }
        .frame(minWidth: 860, minHeight: 640)
        .task { await vm.refresh() }
    }
}
