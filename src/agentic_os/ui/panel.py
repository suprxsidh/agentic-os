# src/agentic_os/ui/panel.py
from __future__ import annotations

from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSStatusWindowLevel,
    NSTextField,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from ..capture import submit_capture
from .geometry import compute_panel_origin

_NSReturnTextMovement = 0x10


class CapturePanel(NSObject):
    def setup_(self, anchor_button) -> None:
        self.anchor_button = anchor_button
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 420, 90),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os")

        self.input = NSTextField.alloc().initWithFrame_(NSMakeRect(16, 46, 388, 24))
        self.input.setPlaceholderString_("capture a task… (!date @client #tag)")
        self.input.setDelegate_(self)
        self.panel.contentView().addSubview_(self.input)

        self.status_label = NSTextField.labelWithString_("")
        self.status_label.setFrame_(NSMakeRect(16, 14, 388, 20))
        self.panel.contentView().addSubview_(self.status_label)

        # Show over maximized/fullscreen apps, on every Space.
        self.panel.setLevel_(NSStatusWindowLevel)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        # NSPanel defaults hidesOnDeactivate to YES; without this an
        # Accessory-policy app's panel opens then immediately hides itself.
        self.panel.setHidesOnDeactivate_(False)

    def toggle(self) -> None:
        if self.panel.isVisible():
            self.panel.orderOut_(None)
            return
        btn_window = self.anchor_button.window()
        btn = btn_window.frame()
        screen = btn_window.screen().visibleFrame()
        size = self.panel.frame().size
        x, y = compute_panel_origin(
            btn.origin.x, btn.origin.y, btn.size.width, btn.size.height,
            screen.origin.x, screen.origin.y, screen.size.width, screen.size.height,
            size.width, size.height,
        )
        self.panel.setFrameOrigin_((x, y))
        self.panel.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.panel.makeFirstResponder_(self.input)

    def controlTextDidEndEditing_(self, notification):
        # Only submit on Return — end-of-editing also fires on Tab/click-away,
        # which would otherwise resubmit stale text when the panel hides.
        movement = notification.userInfo().get("NSTextMovement")
        if movement != _NSReturnTextMovement:
            return
        raw = self.input.stringValue().strip()
        if not raw:
            return
        try:
            message = submit_capture(raw)
        except Exception as exc:  # capture failures surface to the user, not a crash
            message = f"error: {exc}"
        self.status_label.setStringValue_(message)
        self.input.setStringValue_("")
