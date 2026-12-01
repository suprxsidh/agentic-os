# src/agentic_os/ui/app.py
from __future__ import annotations

import subprocess

from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSEventMaskLeftMouseUp,
    NSEventMaskRightMouseUp,
    NSEventTypeRightMouseUp,
    NSImage,
    NSImageRight,
    NSMenu,
    NSMenuItem,
    NSStatusBar,
    NSVariableStatusItemLength,
)
from Foundation import NSObject

from friction_engine.paths import flags_dir

from . import fe_toggle
from .hotkey import HotKeyManager
from .panel import CapturePanel
from .scheduler import (
    ActivityScheduler,
    DigestScheduler,
    KaiScheduler,
    ManagerScheduler,
    PhoneScheduler,
    RoutineScheduler,
)

HOTKEY_SPEC = "⌥Space"
MEETING_APP = "KaiMeetingRoom"


def open_meeting_room() -> None:
    """Open the Kai meeting room app. The old capture panel stays in the code."""
    try:
        subprocess.Popen(["open", "-a", MEETING_APP])
    except OSError:
        pass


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
            "target", "Kai"
        )
        if icon is not None:
            icon.setSize_((16.0, 16.0))
            icon.setTemplate_(True)
            button = self.status.button()
            button.setImage_(icon)
            # No title text: the button's frame (and the highlight/pressed
            # pill macOS draws around it) is sized to the icon image alone,
            # with no invisible padding skewing it off-center.
            button.setImagePosition_(NSImageRight)
            button.setTitle_("")
        else:
            self.status.button().setTitle_("⊙")
        self.status.button().setTarget_(self)
        self.status.button().setAction_("togglePanel:")
        # Left click opens the meeting room; right click shows the menu.
        self.status.button().sendActionOn_(NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp)
        self.fe_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            fe_toggle.title(flags_dir()), "toggleFriction:", ""
        )
        self.fe_item.setTarget_(self)
        self.status_menu = NSMenu.alloc().init()
        self.status_menu.setDelegate_(self)
        self.status_menu.addItem_(self.fe_item)

        self.capture_panel = CapturePanel.alloc().init()
        self.capture_panel.setup_(self.status.button())

        self.hotkeys = HotKeyManager()
        self.hotkeys.register(HOTKEY_SPEC, open_meeting_room)

        self.scheduler = DigestScheduler.alloc().init()
        self.scheduler.start()

        self.kai_scheduler = KaiScheduler.alloc().init()
        self.kai_scheduler.start()

        self.routine_scheduler = RoutineScheduler.alloc().init()
        self.routine_scheduler.start()

        self.activity_scheduler = ActivityScheduler.alloc().init()
        self.activity_scheduler.start()

        self.manager_scheduler = ManagerScheduler.alloc().init()
        self.manager_scheduler.start()

        self.phone_scheduler = PhoneScheduler.alloc().init()
        self.phone_scheduler.start()

    def togglePanel_(self, sender):
        # Menu-bar click opens the meeting room; capture_panel.toggle() still works if wired back.
        event = NSApplication.sharedApplication().currentEvent()
        if event is not None and event.type() == NSEventTypeRightMouseUp:
            self.status.setMenu_(self.status_menu)
            self.status.button().performClick_(None)
            self.status.setMenu_(None)
            return
        open_meeting_room()

    def toggleFriction_(self, sender):
        fe_toggle.toggle(flags_dir())
        sender.setTitle_(fe_toggle.title(flags_dir()))

    def menuNeedsUpdate_(self, menu):
        # Refresh the title each time the menu opens (no timer needed).
        self.fe_item.setTitle_(fe_toggle.title(flags_dir()))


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


def _watch_code_version() -> None:
    """Record the version agentd started with. Warn once (stderr, so the launchd log) when code on disk is newer."""
    import sys
    import threading

    from .. import code_version

    rec = code_version.record_start()

    def check() -> None:
        if code_version.is_stale(rec["started"]):
            print(f"agentd WARNING: code on disk is newer than the code running ({rec['version']}). "
                  "Restart: launchctl kickstart -k gui/$(id -u)/com.suprasidh.agentd", file=sys.stderr, flush=True)
            return
        t = threading.Timer(300, check)
        t.daemon = True
        t.start()

    check()


def main() -> None:
    _watch_code_version()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    _install_edit_menu(app)
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    print("agentd running — ⊙ in the menu bar, ⌥Space to capture", flush=True)
    app.run()


if __name__ == "__main__":
    main()
