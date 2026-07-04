# src/agentic_os/ui/panel.py
from __future__ import annotations

import threading

from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSScrollView,
    NSStatusWindowLevel,
    NSTextField,
    NSTextView,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from .geometry import compute_panel_origin

_NSReturnTextMovement = 0x10


class CapturePanel(NSObject):
    def setup_(self, anchor_button) -> None:
        self.anchor_button = anchor_button
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 420, 300),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os")

        self.input = NSTextField.alloc().initWithFrame_(NSMakeRect(16, 260, 388, 24))
        self.input.setPlaceholderString_("capture, /plate, or ?ask a question…")
        self.input.setDelegate_(self)
        self.panel.contentView().addSubview_(self.input)

        self.output_scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(16, 14, 388, 236))
        self.output_scroll.setHasVerticalScroller_(True)
        self.output_view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, 388, 236))
        self.output_view.setEditable_(False)
        self.output_view.setString_("")
        self.output_scroll.setDocumentView_(self.output_view)
        self.panel.contentView().addSubview_(self.output_scroll)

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
        self.input.setStringValue_("")
        if raw == "/plate":
            threading.Thread(target=self._run_plate, daemon=True).start()
        elif raw.startswith("?"):
            question = raw[1:].strip()
            if question:
                self.output_view.setString_("thinking…")
                threading.Thread(target=self._chat_, args=(question,), daemon=True).start()
        else:
            self._capture_(raw)

    def _capture_(self, raw: str) -> None:
        from ..capture import submit_capture

        try:
            message = submit_capture(raw)
        except Exception as exc:  # capture failures surface to the user, not a crash
            message = f"error: {exc}"
        self.output_view.setString_(message)

    def _fetch_events(self):
        try:
            from ..calendar_source import CalendarAccessDenied, fetch_todays_events
            from datetime import date

            try:
                return fetch_todays_events(date.today())
            except CalendarAccessDenied:
                return []
        except ImportError:
            return []

    def _run_plate(self) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..config import brain_root
        from ..plate import build_plate, render_plate

        events = self._fetch_events()
        try:
            store = BrainStore(brain_root())
            plate = build_plate(store, brain_root(), events, date.today())
            text = render_plate(plate, date.today())
        except Exception as exc:  # any plate-building failure surfaces to the panel, not a crash
            text = f"error: {exc}"
        self.performSelectorOnMainThread_withObject_waitUntilDone_(self.setOutput_, text, False)

    def _chat_(self, question: str) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..chat import handle_chat_message
        from ..config import brain_root, load_env
        from ..providers.chain import ProviderChain
        from ..providers.config import provider_chain_config

        events = self._fetch_events()
        try:
            load_env()
            chain = ProviderChain(provider_chain_config())
            store = BrainStore(brain_root())
            result = handle_chat_message(store, brain_root(), chain, events, question, date.today())
            text = result.reply
            if result.actions_taken:
                text += "\n\n" + "\n".join(result.actions_taken)
        except Exception as exc:  # any provider/config failure surfaces to the panel, not a crash
            text = f"error: {exc}"
        self.performSelectorOnMainThread_withObject_waitUntilDone_(self.setOutput_, text, False)

    def setOutput_(self, text) -> None:
        self.output_view.setString_(text)
