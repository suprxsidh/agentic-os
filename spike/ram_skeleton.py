"""RAM gate skeleton: menu-bar item + toggleable panel. No features.

Run:      uv run python spike/ram_skeleton.py
Measure:  ps -o rss= -p <pid> | awk '{printf "%.1f MB\n", $1/1024}'
Gate:     >300MB idle RSS after 30 min => fall back to Approach B.
"""
import os

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSStatusBar,
    NSStatusWindowLevel,
    NSTextField,
    NSVariableStatusItemLength,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, note):
        self.status = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        self.status.button().setTitle_("⊙")
        self.status.button().setTarget_(self)
        self.status.button().setAction_("togglePanel:")

        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 480, 320),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os RAM spike")
        label = NSTextField.labelWithString_(f"pid {os.getpid()} — measure my RSS")
        label.setFrame_(NSMakeRect(20, 140, 440, 40))
        self.panel.contentView().addSubview_(label)
        # Show over maximized/fullscreen apps, on every Space
        self.panel.setLevel_(NSStatusWindowLevel)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        # NSPanel defaults hidesOnDeactivate to YES (unlike NSWindow). As an
        # Accessory-policy app with no real bundle, activateIgnoringOtherApps_
        # doesn't durably hold activation, so the panel would open then
        # immediately hide itself, looking like clicks do nothing.
        self.panel.setHidesOnDeactivate_(False)

    def togglePanel_(self, sender):
        if self.panel.isVisible():
            self.panel.orderOut_(None)
            return
        # Anchor under the status-item button, clamped to the screen edge
        btn_window = self.status.button().window()
        btn = btn_window.frame()
        screen = btn_window.screen().visibleFrame()
        size = self.panel.frame().size
        x = btn.origin.x + btn.size.width / 2 - size.width / 2
        x = max(screen.origin.x + 8, min(x, screen.origin.x + screen.size.width - size.width - 8))
        y = btn.origin.y - size.height - 4
        self.panel.setFrameOrigin_((x, y))
        self.panel.makeKeyAndOrderFront_(None)
        app = NSApplication.sharedApplication()
        app.activateIgnoringOtherApps_(True)


def main():
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    print(f"spike running, pid={os.getpid()} — ⊙ should be in the menu bar", flush=True)
    app.run()


if __name__ == "__main__":
    main()
