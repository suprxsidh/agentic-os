# src/agentic_os/ui/panel.py
from __future__ import annotations

import logging
import threading

from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSStatusWindowLevel,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject
from WebKit import WKUserContentController, WKWebView, WKWebViewConfiguration

from .geometry import compute_panel_origin, pick_screen

_log = logging.getLogger(__name__)

PANEL_WIDTH = 1040
PANEL_HEIGHT = 640


class CapturePanel(NSObject):
    def setup_(self, anchor_button) -> None:
        self.anchor_button = anchor_button
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, PANEL_WIDTH, PANEL_HEIGHT),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("Kai")
        # Fixed dropdown, not a free-floating window: toggle() always
        # repositions the panel under the anchor button, so don't let the
        # user drag it somewhere else while it's open.
        self.panel.setMovable_(False)

        controller = WKUserContentController.alloc().init()
        controller.addScriptMessageHandler_name_(self, "board")
        config = WKWebViewConfiguration.alloc().init()
        config.setUserContentController_(controller)
        self.webview = WKWebView.alloc().initWithFrame_configuration_(
            NSMakeRect(0, 0, PANEL_WIDTH, PANEL_HEIGHT), config
        )
        self.panel.contentView().addSubview_(self.webview)

        from .aurora_render import render_shell

        # The shell loads exactly once; every later update is an applyState()
        # push, so the WebGL aurora never restarts mid-conversation.
        self.webview.loadHTMLString_baseURL_(render_shell(), None)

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
        # a generation number when it starts; applyState_ drops any payload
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
            self.webview.evaluateJavaScript_completionHandler_("pauseShader()", None)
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
        screens = NSScreen.screens()
        # btn_window.screen() is None when the button window is on no screen
        # (display asleep, not yet placed): fall back instead of crashing.
        chosen = pick_screen(
            btn_window.screen(), NSScreen.mainScreen(), screens[0] if screens else None
        )
        if chosen is None:
            _log.warning("panel toggle: no screen available, not showing panel")
            print("kai panel: no screen available, toggle ignored", flush=True)
            return
        screen = chosen.visibleFrame()
        size = self.panel.frame().size
        x, y = compute_panel_origin(
            btn.origin.x, btn.origin.y, btn.size.width, btn.size.height,
            screen.origin.x, screen.origin.y, screen.size.width, screen.size.height,
            size.width, size.height,
        )
        self.panel.setFrameOrigin_((x, y))
        self.panel.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.panel.makeFirstResponder_(self.webview)
        self.webview.evaluateJavaScript_completionHandler_(
            "resumeShader(); focusSay();", None
        )
        greeting_override = self._maybe_resume_session()
        if greeting_override is not None:
            self._say_line(greeting_override)
        else:
            self.refreshBoard_(None)

    def _maybe_resume_session(self) -> str | None:
        """Same-day resume: toggle()'s hide path wipes chat_history in
        memory, but today's session file (see sessions.py) survives — load
        its tail back in on reopen instead of amnesia-ing every hide/show.
        A new day (no file, or nothing in it yet) starts fresh, still via
        the normal brief-based greeting. Returns a greeting override string
        when there's something to announce, else None."""
        if self.chat_history:
            return None  # already mid-conversation this open; nothing to resume
        from datetime import date

        from .. import sessions
        from ..config import brain_root

        root = brain_root()
        today = date.today()
        late_reply = sessions.consume_late_reply(root, today)
        tail = sessions.load_today_tail(root, today)
        if tail:
            self.chat_history = tail
        if late_reply:
            return f"While you were gone, I finished answering: {late_reply}"
        if tail:
            return "Picking back up from earlier today — go on."
        return None

    # --- input dispatch -------------------------------------------------

    # Not "_dispatch": NSObject already responds to a private 0-arg
    # `_dispatch` selector, and PyObjC rejects the override at import time.
    def _dispatch_input(self, raw: str) -> None:
        from ..routing import route_input

        kind, payload = route_input(raw, len(self.pending_actions))
        if kind == "plate":
            self.refreshBoard_(None)
        elif kind == "confirm":
            self._start_confirm(self.pending_actions[0].id)
        elif kind == "confirm_ambiguous":
            self._say_line("multiple proposals pending — use the Confirm buttons")
        elif kind == "capture":
            threading.Thread(
                target=self._capture_, args=(payload,), daemon=True
            ).start()
        elif kind == "chat":
            self.webview.evaluateJavaScript_completionHandler_("showThinking()", None)
            gen = self._chat_gen
            threading.Thread(
                target=self._chat_, args=(payload,), daemon=True
            ).start()
            threading.Thread(
                target=self._latencyNotice_, args=(gen,), daemon=True
            ).start()

    def _latencyNotice_(self, gen: int) -> None:
        """Latency-honesty surface: if a reply is taking a while, say so
        instead of leaving an inert spinner — the backend really can be
        slow (gateway roulette, provider failover), and pretending
        otherwise reads as broken, not patient."""
        import time

        time.sleep(5)
        if gen != self._chat_gen:
            return  # answered already, or conversation moved on — nothing to say
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            self.showSlowNotice_, None, False
        )

    def showSlowNotice_(self, _sender) -> None:
        import json as json_mod

        msg = "still working on it — this backend is being slow tonight"
        self.webview.evaluateJavaScript_completionHandler_(
            f"showThinking({json_mod.dumps(msg)})", None
        )

    # --- board building (background threads) ----------------------------

    def refreshBoard_(self, sender) -> None:
        threading.Thread(
            target=self._rebuild_and_push, args=(None,), daemon=True
        ).start()

    def _say_line(self, message: str) -> None:
        threading.Thread(
            target=self._rebuild_and_push, args=(message,), daemon=True
        ).start()

    def _greeting_line(self) -> str:
        """Kai's opening line: today's real brief if there is one, else a
        quiet default. Deliberately not an LLM call — no per-open latency
        or gateway roulette."""
        try:
            import json as json_mod
            from datetime import date

            from ..config import state_dir

            payload = json_mod.loads((state_dir() / "latest_brief.json").read_text())
            if payload.get("date") == date.today().isoformat() and payload.get("text"):
                return payload["text"]
        except (OSError, ValueError):
            pass
        return "You're here. What are we doing tonight?"

    def _fetch_events(self):
        """Returns (events, calendar_error). Denied/failed access is a flagged
        degradation, never a crash and never conflated with an empty day."""
        try:
            from datetime import date

            from ..calendar_source import fetch_todays_events

            return fetch_todays_events(date.today()), False
        except Exception:
            return [], True

    def _fetch_week_events(self):
        """Returns (events, week_error) for today + next 6 days — backs the
        week strip / tomorrow peek so seeing tomorrow doesn't cost a chat
        round-trip through list_events."""
        try:
            from datetime import date

            from ..calendar_source import fetch_events_range

            return fetch_events_range(date.today(), days=7), False
        except Exception:
            return [], True

    def _rebuild_and_push(self, line_text: str | None) -> None:
        """Build the board and push it into the live shell as JSON.
        line_text None = leave Kai's line alone — unless the conversation
        hasn't started, in which case she greets."""
        with self._board_gen_lock:
            self._board_gen += 1
            gen = self._board_gen

        import json as json_mod
        from datetime import date

        from .. import project_visibility
        from ..board import build_board
        from ..brain import BrainStore
        from ..config import brain_root, state_dir
        from .aurora_render import render_state
        from .text_render import render_md_block

        try:
            events, calendar_error = self._fetch_events()
            week_events, week_error = self._fetch_week_events()
            hidden = project_visibility.load_hidden(state_dir())
            store = BrainStore(brain_root())
            model = build_board(
                store, brain_root(), events, date.today(),
                calendar_error=calendar_error,
                week_events=week_events, week_error=week_error,
                hidden_projects=frozenset(hidden),
            )
            if line_text is None and not self.chat_history:
                line_text = self._greeting_line()
            line_html = render_md_block(line_text) if line_text is not None else None
            state = render_state(
                model, line_html,
                [(p.id, p.description) for p in self.pending_actions],
            )
        except Exception as exc:  # board failures surface in her line, not a crash
            state = {
                "schedule_html": "", "tasks_html": "",
                "line_html": render_md_block(f"board error: {exc}"),
                "pending_html": "",
            }
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            self.applyState_, (gen, json_mod.dumps(state)), False
        )

    def applyState_(self, payload) -> None:
        gen, state_json = payload
        if gen != self._board_gen:
            return  # stale push — a newer rebuild was dispatched after this one
        # json.dumps default ensure_ascii=True keeps the payload safe to
        # inline into a JS call — no U+2028/29 hazards.
        self.webview.evaluateJavaScript_completionHandler_(
            f"applyState({state_json})", None
        )

    # --- actions ---------------------------------------------------------

    def _capture_(self, raw: str) -> None:
        from ..capture import submit_capture

        try:
            message = submit_capture(raw)
        except Exception as exc:  # capture failures surface to the user, not a crash
            message = f"error: {exc}"
        self._rebuild_and_push(message)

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
        pending = None
        try:
            load_env()
            chain = ProviderChain(provider_chain_config())
            store = BrainStore(brain_root())
            result = handle_chat_message(
                store, brain_root(), chain, events, question, date.today(),
                history=history, upcoming=upcoming,
            )
            text = result.reply
            if result.actions_taken:
                text += "\n\n" + "\n".join(result.actions_taken)
            if not text.strip():
                # a reply that is empty after actions-block stripping would
                # render as a blank overlay bar — indistinguishable from "no
                # answer at all"
                text = "(model returned an empty reply — try rephrasing)"
            pending = result.pending
        except Exception as exc:  # provider/config failures surface; history preserved
            text = f"error: {exc}"

        # Persist the exchange regardless of whether this conversation is
        # still the live one — a completed-but-superseded reply (panel
        # closed/reopened mid-flight) must never just vanish. Marking it
        # [late] here is what lets the next panel open surface "while you
        # were gone, I finished answering: ..." instead of silence.
        from .. import sessions

        late = gen != self._chat_gen
        sessions.append_exchange(brain_root(), date.today(), question, text, late=late)
        if late:
            return  # this reply belongs to a dead conversation — persisted, not lost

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
        if pending is not None:
            self.pending_actions = pending
        self._rebuild_and_push(text)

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
        if action == "say":
            try:
                text = str(body["text"])
            except (TypeError, KeyError):
                return
            self._dispatch_input(text)
        elif action == "ready":
            self.refreshBoard_(None)
        elif action == "complete_task":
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
        elif action == "defer_task":
            try:
                category = str(body["category"])
                index = int(body["index"])
                when = str(body["when"])
            except (TypeError, KeyError, ValueError):
                return
            threading.Thread(
                target=self._defer_task, args=(category, index, when), daemon=True
            ).start()
        elif action == "toggle_project":
            try:
                stem = str(body["stem"])
            except (TypeError, KeyError):
                return
            threading.Thread(
                target=self._toggle_project, args=(stem,), daemon=True
            ).start()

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
        self._rebuild_and_push(message)

    def _complete_task_(self, category: str, index: int) -> None:
        from ..brain import BrainStore
        from ..config import brain_root

        try:
            task = BrainStore(brain_root()).complete(category, index)
            message = f"completed: {task.text}"
        except Exception as exc:  # stale index / bad category surfaces in her line
            message = f"error completing task: {exc}"
        self._rebuild_and_push(message)

    def _defer_task(self, category: str, index: int, when: str) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..config import brain_root
        from ..task_model import resolve_defer_date

        try:
            new_due = resolve_defer_date(when, date.today())
            task = BrainStore(brain_root()).defer(category, index, new_due)
            message = f"moved to {new_due.isoformat()}: {task.text}"
        except (IndexError, ValueError) as exc:  # stale index / bad target surfaces, not a crash
            message = f"error deferring task: {exc}"
        self._rebuild_and_push(message)

    def _toggle_project(self, stem: str) -> None:
        from .. import project_visibility
        from ..config import state_dir

        try:
            now_hidden = project_visibility.toggle_hidden(state_dir(), stem)
            message = f"{'hid' if now_hidden else 'unhid'} project: {stem}"
        except Exception as exc:  # belt and braces — this must never crash the panel
            message = f"error toggling project visibility: {exc}"
        self._rebuild_and_push(message)
