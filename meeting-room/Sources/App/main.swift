import AppKit
import SwiftUI
import MeetingRoomCore

@MainActor final class Delegate: NSObject, NSApplicationDelegate {
    static let demo = ProcessInfo.processInfo.environment["KAI_ROOM_DEMO"] == "1"
    /// Demo runs stay in the background unless asked, so they do not steal focus.
    static let activates = (!demo || ProcessInfo.processInfo.environment["KAI_ROOM_DEMO_ACTIVATE"] == "1")
        && ProcessInfo.processInfo.environment["KAI_ROOM_NO_ACTIVATE"] != "1"
        && ProcessInfo.processInfo.environment["KAI_ROOM_HIDDEN"] != "1"
    /// KAI_ROOM_HIDDEN=1 keeps the window ordered out: automated runs never show it.
    static let hidden = ProcessInfo.processInfo.environment["KAI_ROOM_HIDDEN"] == "1"
    func showWindow() {
        if Delegate.hidden { window.orderOut(nil); return }
        if Delegate.activates { window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true) }
        else { window.orderFrontRegardless() }
    }
    let vm = RoomViewModel(engine: Delegate.demo ? DemoEngine() : ProcessEngine())
    var window: NSWindow!
    var pending: [RoomLink] = []

    func applicationWillFinishLaunching(_ n: Notification) {
        NSAppleEventManager.shared().setEventHandler(
            self, andSelector: #selector(handleURL(_:reply:)),
            forEventClass: AEEventClass(kInternetEventClass), andEventID: AEEventID(kAEGetURL))
    }

    @objc func handleURL(_ event: NSAppleEventDescriptor, reply: NSAppleEventDescriptor) {
        guard let s = event.paramDescriptor(forKeyword: keyDirectObject)?.stringValue,
              let link = RoomLink.parse(s) else { return }
        guard window != nil else { pending.append(link); return }
        run(link)
    }

    func run(_ link: RoomLink) {
        showWindow()
        Task { await vm.open(link) }
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 960, height: 720),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "Kai Meeting Room"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.backgroundColor = NSColor(red: 0.004, green: 0.004, blue: 0.012, alpha: 1)
        window.contentView = NSHostingView(rootView: RoomView(vm: vm))
        window.center()
        showWindow()
        Task { await vm.appLaunched() }
        if Delegate.demo, ProcessInfo.processInfo.environment["KAI_ROOM_DEMO_SCRIPT"] == "1" { runDemoScript() }
        NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [vm] _ in Task { @MainActor in await vm.appBecameActive() } }
        let queued = pending; pending = []
        for l in queued { run(l) }
    }
    /// Scripted demo for screenshots: fills the thread with canned content.
    func runDemoScript() {
        Task { @MainActor in
            await vm.refresh()
            vm.mode = .kai
            vm.input = "what is nebula up to?"
            await vm.submit()
            vm.mode = .oneOnOne
            vm.talkTo("nebula")
            vm.input = "give me the full status"
            await vm.submit()
            vm.talkTo("paperplane")
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }
    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows f: Bool) -> Bool {
        showWindow(); return true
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
