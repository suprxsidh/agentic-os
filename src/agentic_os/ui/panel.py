# src/agentic_os/ui/panel.py
from __future__ import annotations

import threading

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
from WebKit import WKUserContentController, WKWebView, WKWebViewConfiguration

from .geometry import compute_panel_origin

_NSReturnTextMovement = 0x10

PANEL_WIDTH = 680
PANEL_HEIGHT = 520


class CapturePanel(NSObject):
    def setup_(self, anchor_button) -> None:
        self.anchor_button = anchor_button
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, PANEL_WIDTH, PANEL_HEIGHT),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os")

        self.input = NSTextField.alloc().initWithFrame_(
            NSMakeRect(16, PANEL_HEIGHT - 40, PANEL_WIDTH - 32, 24)
        )
        self.input.setPlaceholderString_("talk to me — !date @client #tag saves a task")
        self.input.setDelegate_(self)
        self.panel.contentView().addSubview_(self.input)

        controller = WKUserContentController.alloc().init()
        controller.addScriptMessageHandler_name_(self, "board")
        config = WKWebViewConfiguration.alloc().init()
        config.setUserContentController_(controller)
        self.webview = WKWebView.alloc().initWithFrame_configuration_(
            NSMakeRect(16, 14, PANEL_WIDTH - 32, PANEL_HEIGHT - 62), config
        )
        self.panel.contentView().addSubview_(self.webview)

        # Show over maximized/fullscreen apps, on every Space.
        self.panel.setLevel_(NSStatusWindowLevel)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        # NSPanel defaults hidesOnDeactivate to YES; without this an
        # Accessory-policy app's panel opens then immediately hides itself.
        self.panel.setHidesOnDeactivate_(False)

        # Guards against out-of-order board rebuilds: five call sites kick off
        # background rebuild threads un-sequenced, so whichever finishes last
        # wins the webview even if it was dispatched first. Each rebuild grabs
        # a generation number when it starts; setBoardHTML_ drops any payload
        # whose generation is no longer the latest issued.
        self._board_gen = 0
        self._board_gen_lock = threading.Lock()

        # Conversation state. Touched from worker threads and the main thread;
        # single-user + GIL makes plain lists safe here (same stance as the
        # rest of the panel's state).
        self.chat_history: list = []
        self.pending_actions: list = []

        # Guards against a _chat_ call finishing after the panel was closed
        # (and later reopened for a new conversation): toggle's hide path
        # bumps this before clearing chat_history/pending_actions, so a
        # stale in-flight completion can tell it no longer belongs to the
        # current conversation and skip committing state / rendering.
        # Same single-user/GIL stance as the rest of the panel's state —
        # only written on the main thread (toggle), read from workers.
        self._chat_gen = 0

    def toggle(self) -> None:
        if self.panel.isVisible():
            history = self.chat_history
            self._chat_gen += 1  # invalidate any in-flight _chat_ for this conversation
            self.chat_history = []
            self.pending_actions = []  # confirm must never fire against a stale conversation
            if history:
                threading.Thread(target=self._distill_, args=(history,), daemon=True).start()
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
        self.refreshBoard_(None)

    # --- input dispatch -------------------------------------------------

    def controlTextDidEndEditing_(self, notification):
        # Only submit on Return — end-of-editing also fires on Tab/click-away,
        # which would otherwise resubmit stale text when the panel hides.
        movement = notification.userInfo().get("NSTextMovement")
        if movement != _NSReturnTextMovement:
            return
        raw = self.input.stringValue()
        self.input.setStringValue_("")
        self._dispatch(raw)

    def _dispatch(self, raw: str) -> None:
        from ..routing import route_input

        kind, payload = route_input(raw, len(self.pending_actions))
        if kind == "plate":
            self.refreshBoard_(None)
        elif kind == "confirm":
            self._start_confirm(self.pending_actions[0].id)
        elif kind == "confirm_ambiguous":
            self._reload_with_overlay(
                "multiple proposals pending — use the Confirm buttons"
            )
        elif kind == "capture":
            threading.Thread(
                target=self._capture_, args=(payload,), daemon=True
            ).start()
        elif kind == "chat":
            self._reload_with_overlay("thinking…")
            threading.Thread(
                target=self._chat_, args=(payload,), daemon=True
            ).start()

    # --- board building (background threads) ----------------------------

    def refreshBoard_(self, sender) -> None:
        threading.Thread(
            target=self._rebuild_and_show, args=(None,), daemon=True
        ).start()

    def _reload_with_overlay(self, message: str) -> None:
        threading.Thread(
            target=self._rebuild_and_show, args=(message,), daemon=True
        ).start()

    def _fetch_events(self):
        """Returns (events, calendar_error). Denied/failed access is a flagged
        degradation, never a crash and never conflated with an empty day."""
        try:
            from datetime import date

            from ..calendar_source import fetch_todays_events

            return fetch_todays_events(date.today()), False
        except Exception:
            return [], True

    def _rebuild_and_show(self, overlay: str | None) -> None:
        with self._board_gen_lock:
            self._board_gen += 1
            gen = self._board_gen

        from datetime import date

        from ..board import build_board
        from ..brain import BrainStore
        from ..config import brain_root
        from .board_render import render_board

        try:
            events, calendar_error = self._fetch_events()
            store = BrainStore(brain_root())
            model = build_board(
                store, brain_root(), events, date.today(),
                calendar_error=calendar_error,
            )
            kai_brief = None
            try:
                import json as json_mod

                from ..config import state_dir

                payload = json_mod.loads((state_dir() / "latest_brief.json").read_text())
                if payload.get("date") == date.today().isoformat():
                    kai_brief = payload.get("text")
            except (OSError, ValueError):
                pass
            html = render_board(
                model, date.today(), overlay=overlay,
                pending=[(p.id, p.description) for p in self.pending_actions],
                kai_brief=kai_brief,
            )
        except Exception as exc:  # board failures surface in the panel, not a crash
            import html as html_mod

            html = (
                "<!doctype html><html><body><pre>board error: "
                f"{html_mod.escape(str(exc))}</pre></body></html>"
            )
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            self.setBoardHTML_, (gen, html), False
        )

    def setBoardHTML_(self, payload) -> None:
        gen, html = payload
        if gen != self._board_gen:
            return  # stale render — a newer rebuild was dispatched after this one
        self.webview.loadHTMLString_baseURL_(html, None)

    # --- actions ---------------------------------------------------------

    def _capture_(self, raw: str) -> None:
        from ..capture import submit_capture

        try:
            message = submit_capture(raw)
        except Exception as exc:  # capture failures surface to the user, not a crash
            message = f"error: {exc}"
        self._rebuild_and_show(message)

    def _chat_(self, question: str) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..chat import handle_chat_message
        from ..config import brain_root, load_env
        from ..providers import ChatMessage
        from ..providers.chain import ProviderChain
        from ..providers.config import provider_chain_config

        events, _ = self._fetch_events()
        # A week of events so "move X tomorrow / on Friday" can resolve —
        # today's list alone made every non-today event invisible to the model.
        try:
            from ..calendar_source import fetch_events_range

            upcoming = fetch_events_range(date.today(), days=8)
        except Exception:
            upcoming = None
        history = list(self.chat_history)
        gen = self._chat_gen
        try:
            load_env()
            chain = ProviderChain(provider_chain_config())
            store = BrainStore(brain_root())
            result = handle_chat_message(
                store, brain_root(), chain, events, question, date.today(),
                history=history, upcoming=upcoming,
            )
            if gen != self._chat_gen:
                return  # panel closed/reopened mid-flight — this reply belongs to a dead conversation
            text = result.reply
            if result.actions_taken:
                text += "\n\n" + "\n".join(result.actions_taken)
            if not text.strip():
                # a reply that is empty after actions-block stripping would
                # render as a blank overlay bar — indistinguishable from "no
                # answer at all"
                text = "(model returned an empty reply — try rephrasing)"
            # History stores the full rendered outcome, not just the prose:
            # action results ("created: …") are how the model learns on the
            # next turn that its command ran — a create-reply that was only an
            # actions block would otherwise leave an empty assistant turn and
            # the model re-creates instead of updating ("actually make it 4pm"
            # bug, 2026-07-07). Also guarantees non-empty assistant content,
            # which some providers reject outright.
            self.chat_history = history + [
                ChatMessage(role="user", content=question),
                ChatMessage(role="assistant", content=text),
            ]
            self.pending_actions = result.pending
        except Exception as exc:  # provider/config failures surface; history preserved
            if gen != self._chat_gen:
                return
            text = f"error: {exc}"
        self._rebuild_and_show(text)

    def _distill_(self, history) -> None:
        # Best-effort by design: never surface anything, never crash the app.
        try:
            from datetime import date

            from ..config import brain_root, load_env, state_dir
            from ..distill import distill_conversation
            from ..providers.chain import ProviderChain
            from ..providers.config import provider_chain_config

            load_env()
            chain = ProviderChain(provider_chain_config())
            distill_conversation(chain, brain_root(), history, date.today(), state_dir())
        except Exception:
            pass

    # --- WKScriptMessageHandler ------------------------------------------

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        body = message.body()
        try:
            action = body["action"]
        except (TypeError, KeyError):
            return
        if action == "complete_task":
            try:
                category = str(body["category"])
                index = int(body["index"])
            except (TypeError, KeyError, ValueError):
                return
            threading.Thread(
                target=self._complete_task_, args=(category, index), daemon=True
            ).start()
        elif action == "confirm_pending":
            try:
                pid = int(body["id"])
            except (TypeError, KeyError, ValueError):
                return
            self._start_confirm(pid)

    def _start_confirm(self, pid: int) -> None:
        matches = [p for p in self.pending_actions if p.id == pid]
        if not matches:
            return  # stale click after panel close/new chat replaced the proposals
        self.pending_actions = [p for p in self.pending_actions if p.id != pid]
        threading.Thread(
            target=self._execute_pending, args=(matches[0],), daemon=True
        ).start()

    def _execute_pending(self, pending) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..chat import execute_pending
        from ..config import brain_root

        try:
            message = execute_pending(
                BrainStore(brain_root()), brain_root(), date.today(), pending
            )
        except Exception as exc:  # belt and braces — execute_pending shouldn't raise
            message = f"error: {exc}"
        self._rebuild_and_show(message)

    def _complete_task_(self, category: str, index: int) -> None:
        from ..brain import BrainStore
        from ..config import brain_root

        try:
            task = BrainStore(brain_root()).complete(category, index)
            message = f"completed: {task.text}"
        except Exception as exc:  # stale index / bad category surfaces in overlay
            message = f"error completing task: {exc}"
        self._rebuild_and_show(message)
