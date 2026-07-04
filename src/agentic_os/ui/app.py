# src/agentic_os/ui/app.py
from __future__ import annotations

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSStatusBar,
    NSVariableStatusItemLength,
)
from Foundation import NSObject

from .hotkey import HotKeyManager
from .panel import CapturePanel
from .scheduler import DigestScheduler

HOTKEY_SPEC = "⌥Space"


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, note):
        self.status = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        self.status.button().setTitle_("⊙")
        self.status.button().setTarget_(self)
        self.status.button().setAction_("togglePanel:")

        self.capture_panel = CapturePanel.alloc().init()
        self.capture_panel.setup_(self.status.button())

        self.hotkeys = HotKeyManager()
        self.hotkeys.register(HOTKEY_SPEC, self.capture_panel.toggle)

        self.scheduler = DigestScheduler.alloc().init()
        self.scheduler.start()

    def togglePanel_(self, sender):
        self.capture_panel.toggle()


def main() -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    print("agentd running — ⊙ in the menu bar, ⌥Space to capture", flush=True)
    app.run()


if __name__ == "__main__":
    main()
