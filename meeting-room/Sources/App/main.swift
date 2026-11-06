import AppKit
import SwiftUI
import MeetingRoomCore

@MainActor final class Delegate: NSObject, NSApplicationDelegate {
    let vm = RoomViewModel(engine: ProcessEngine())
    var window: NSWindow!

    func applicationDidFinishLaunching(_ n: Notification) {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 960, height: 720),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Kai Meeting Room"
        window.contentView = NSHostingView(rootView: RoomView(vm: vm))
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        Task { await vm.appLaunched() }
        NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [vm] _ in Task { @MainActor in await vm.appBecameActive() } }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }
    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows f: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil); return true
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let menuBar = NSMenu(); let appItem = NSMenuItem(); menuBar.addItem(appItem)
let appMenu = NSMenu(); appMenu.addItem(withTitle: "Quit Kai Meeting Room", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
appItem.submenu = appMenu
let editItem = NSMenuItem(); menuBar.addItem(editItem)
let edit = NSMenu(title: "Edit"); editItem.submenu = edit
for (t, a, k) in [("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")] {
    edit.addItem(withTitle: t, action: Selector(a), keyEquivalent: k)
}
app.mainMenu = menuBar
let delegate = Delegate()
app.delegate = delegate
app.run()
