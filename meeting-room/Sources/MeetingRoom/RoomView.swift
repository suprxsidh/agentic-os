import SwiftUI

public struct RoomView: View {
    @ObservedObject var vm: RoomViewModel
    @StateObject private var activity = WindowActivity()
    public init(vm: RoomViewModel) { self.vm = vm }

    public var body: some View {
        ZStack {
            AuroraBackground().ignoresSafeArea()
            GrainOverlay().ignoresSafeArea()
            VStack(spacing: 12) {
                AskStrip(vm: vm)
                SeatStrip(vm: vm)
                ThreadView(vm: vm)
                InputBar(vm: vm)
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 16)
            .padding(.top, 28)
            .ignoresSafeArea(.container, edges: .top)
            .animation(.easeInOut(duration: 0.2), value: vm.asking.isEmpty)
        }
        .environmentObject(activity)
        .background(WindowReader(activity: activity))
        .tint(Palette.accent)
        .preferredColorScheme(.dark)
        .frame(minWidth: 860, minHeight: 640)
        .task { await vm.refresh() }
    }
}
