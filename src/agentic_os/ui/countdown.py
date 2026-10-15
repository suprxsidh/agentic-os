# src/agentic_os/ui/countdown.py
"""Floating countdown panel: live seconds plus a Cancel button.
Main thread only. Calls on_result(cancelled: bool) exactly once."""
from __future__ import annotations

from AppKit import (
    NSBackingStoreBuffered,
    NSEvent,
    NSButton,
    NSFont,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSStatusWindowLevel,
    NSTextField,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject, NSTimer

WIDTH, HEIGHT = 380, 160


def seconds_text(remaining: int) -> str:
    """Short on purpose: it lives in its own big label so it is never clipped."""
    return f"{remaining} s"


def _make_label(frame, text, size, bold):
    f = NSTextField.alloc().initWithFrame_(frame)
    f.setStringValue_(text)
    f.setEditable_(False)
    f.setBezeled_(False)
    f.setDrawsBackground_(False)
    f.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    return f


def _screen_with_mouse():
    """The screen the pointer is on, else the menu-bar screen."""
    m = NSEvent.mouseLocation()
    for sc in NSScreen.screens():
        f = sc.frame()
        if f.origin.x <= m.x < f.origin.x + f.size.width and f.origin.y <= m.y < f.origin.y + f.size.height:
            return sc
    return NSScreen.screens()[0]


class CountdownPanel(NSObject):
    def setup_(self, cfg) -> None:
        title, detail, seconds, on_result = cfg
        self.title_text = title
        self.remaining = int(seconds)
        self.on_result = on_result
        self.finished = False

        screen = _screen_with_mouse().visibleFrame()
        x = screen.origin.x + screen.size.width - WIDTH - 24
        y = screen.origin.y + screen.size.height - HEIGHT - 24
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, WIDTH, HEIGHT), NSWindowStyleMaskTitled, NSBackingStoreBuffered, False
        )
        self.panel.setTitle_("Kai")
        self.panel.setLevel_(NSStatusWindowLevel)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        self.panel.setReleasedWhenClosed_(False)
        # NSPanel hides when the app is inactive; an accessory app never is (smoke test 2026-10-15).
        self.panel.setHidesOnDeactivate_(False)
        view = self.panel.contentView()

        self.count_field = _make_label(NSMakeRect(16, 112, WIDTH - 32, 38), seconds_text(self.remaining), 30, True)
        view.addSubview_(self.count_field)
        title_field = _make_label(NSMakeRect(16, 88, WIDTH - 32, 20), title, 13, True)
        title_field.setLineBreakMode_(4)  # truncate tail; seconds live in their own label
        view.addSubview_(title_field)
        view.addSubview_(_make_label(NSMakeRect(16, 46, WIDTH - 32, 38), detail, 12, False))
        cancel = NSButton.alloc().initWithFrame_(NSMakeRect(WIDTH - 116, 10, 100, 30))
        cancel.setTitle_("Cancel")
        cancel.setBezelStyle_(1)
        cancel.setKeyEquivalent_("\x1b")
        cancel.setTarget_(self)
        cancel.setAction_("cancel:")
        view.addSubview_(cancel)

        self.panel.orderFrontRegardless()
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            1.0, self, "tick:", None, True
        )

    def tick_(self, timer) -> None:
        self.remaining -= 1
        if self.remaining <= 0:
            self.finishWith_(False)
        else:
            self.count_field.setStringValue_(seconds_text(self.remaining))

    def cancel_(self, sender) -> None:
        self.finishWith_(True)

    def finishWith_(self, cancelled) -> None:
        cancelled = bool(cancelled)
        if self.finished:
            return
        self.finished = True
        self.timer.invalidate()
        self.panel.orderOut_(None)
        self.on_result(cancelled)


_live: list[CountdownPanel] = []  # keep a reference so ObjC does not free it mid-countdown


def show_countdown(title: str, detail: str, seconds: int, on_result) -> None:
    """Show the panel. Must be called on the main thread."""
    panel = CountdownPanel.alloc().init()
    _live.append(panel)

    def done(cancelled: bool) -> None:
        _live.remove(panel)
        on_result(cancelled)

    panel.setup_((title, detail, seconds, done))
