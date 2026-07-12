# src/agentic_os/ui/app.py
from __future__ import annotations

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSImage,
    NSImageRight,
    NSMenu,
    NSMenuItem,
    NSStatusBar,
    NSVariableStatusItemLength,
)
from Foundation import NSObject

from .hotkey import HotKeyManager
from .panel import CapturePanel
from .scheduler import DigestScheduler, KaiScheduler

HOTKEY_SPEC = "⌥Space"


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, note):
        self.status = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        # Plain unicode glyph titles (previously "⊙") render with uneven side
        # bearing in the menu bar font, reading as a misplaced icon with an
        # oversized gap next to neighboring items. A template SF Symbol image
        # sizes/pads itself the same way system menu bar icons do — but at its
        # default canvas size it's still wider than other menu bar icons
        # (measured ~97px to the next item vs ~70px elsewhere), so pin it down
        # to the standard 16x16pt menu bar glyph size.
        icon = NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            "target", "agentic-os"
        )
        if icon is not None:
            icon.setSize_((16.0, 16.0))
            icon.setTemplate_(True)
            button = self.status.button()
            button.setImage_(icon)
            # NSStatusItem has no "shift my icon N points" API — position is
            # OS-managed. This is the standard workaround: an invisible
            # spaces-only title placed before the image (imagePosition=Right)
            # pads the button on the left, pushing the visible glyph right.
            # Also widens the button's own clickable frame on the left, so
            # keep this as small as looks right — went 10 -> 5 -> 3 spaces
            # as the left side kept extending too far. Re-tune further if
            # it's still off.
            button.setImagePosition_(NSImageRight)
            button.setTitle_(" " * 3)
        else:
            self.status.button().setTitle_("⊙")
        self.status.button().setTarget_(self)
        self.status.button().setAction_("togglePanel:")

        self.capture_panel = CapturePanel.alloc().init()
        self.capture_panel.setup_(self.status.button())

        self.hotkeys = HotKeyManager()
        self.hotkeys.register(HOTKEY_SPEC, self.capture_panel.toggle)

        self.scheduler = DigestScheduler.alloc().init()
        self.scheduler.start()

        self.kai_scheduler = KaiScheduler.alloc().init()
        self.kai_scheduler.start()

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
