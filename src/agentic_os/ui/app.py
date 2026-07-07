# src/agentic_os/ui/app.py
from __future__ import annotations

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSMenu,
    NSMenuItem,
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


def _install_edit_menu(app) -> None:
    """Cmd+V/C/X/A route through main-menu key equivalents on macOS; an
    accessory app with no menu silently loses all clipboard shortcuts in
    its text fields. The menu is never visible (no Dock/menu bar presence),
    it exists purely so the key equivalents resolve."""
    main_menu = NSMenu.alloc().init()
    edit_holder = NSMenuItem.alloc().init()
    main_menu.addItem_(edit_holder)
    edit_menu = NSMenu.alloc().initWithTitle_("Edit")
    for title, action, key in (
        ("Undo", "undo:", "z"),
        ("Cut", "cut:", "x"),
        ("Copy", "copy:", "c"),
        ("Paste", "paste:", "v"),
        ("Select All", "selectAll:", "a"),
    ):
        edit_menu.addItemWithTitle_action_keyEquivalent_(title, action, key)
    edit_holder.setSubmenu_(edit_menu)
    app.setMainMenu_(main_menu)


def main() -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    _install_edit_menu(app)
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    print("agentd running — ⊙ in the menu bar, ⌥Space to capture", flush=True)
    app.run()


if __name__ == "__main__":
    main()
