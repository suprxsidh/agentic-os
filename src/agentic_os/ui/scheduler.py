# src/agentic_os/ui/scheduler.py
from __future__ import annotations

import threading
from datetime import datetime

from Foundation import NSObject, NSTimer

from .. import config, digest
from ..brain import BrainStore
from ..calendar_source import fetch_todays_events

DIGEST_CHECK_INTERVAL_SECONDS = 60.0


class DigestScheduler(NSObject):
    def start(self) -> None:
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            DIGEST_CHECK_INTERVAL_SECONDS, self, "checkDigest:", None, True
        )

    def checkDigest_(self, timer) -> None:
        threading.Thread(target=self._maybe_send_digest, daemon=True).start()

    def _maybe_send_digest(self) -> None:
        now = datetime.now()
        state_dir = config.state_dir()
        last_fired = digest.load_last_fired(state_dir)

        if not digest.should_fire(now, config.digest_time(), last_fired):
            return

        today = now.date()
        try:
            try:
                events = fetch_todays_events(today)
            except Exception as exc:
                print(f"calendar fetch failed, continuing without events: {exc}")
                events = []
            store = BrainStore(config.brain_root())
            text = digest.build_digest_text(store, config.brain_root(), events, today)
            digest.send_notification("What's on your plate", text)
        except Exception as exc:  # any digest failure is logged, not fatal to agentd
            print(f"digest error: {exc}")
        finally:
            digest.save_last_fired(state_dir, today)


KAI_CHECK_INTERVAL_SECONDS = 60.0


class KaiScheduler(NSObject):
    def start(self) -> None:
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            KAI_CHECK_INTERVAL_SECONDS, self, "checkKai:", None, True
        )

    def checkKai_(self, timer) -> None:
        threading.Thread(target=self._maybe_tick, daemon=True).start()

    def _maybe_tick(self) -> None:
        from .. import heartbeat
        from ..providers.chain import ProviderChain
        from ..providers.config import provider_chain_config

        now = datetime.now()
        state_dir = config.state_dir()
        if not heartbeat.should_tick(now, heartbeat.load_state(state_dir)):
            return
        try:
            try:
                events = fetch_todays_events(now.date())
            except Exception as exc:
                print(f"kai: calendar fetch failed, ticking without events: {exc}")
                events = []
            config.load_env()
            heartbeat.run_tick(
                now,
                store=BrainStore(config.brain_root()),
                brain_root=config.brain_root(),
                state_dir=state_dir,
                chain=ProviderChain(provider_chain_config()),
                events=events,
            )
        except Exception as exc:  # heartbeat failures are logged, never fatal to agentd
            print(f"kai tick error: {exc}")


ROUTINE_CHECK_INTERVAL_SECONDS = 60.0
WAKE_SETTLE_SECONDS = 15.0


def _main_thread_countdown(seconds, on_result) -> None:
    from PyObjCTools import AppHelper

    from .countdown import show_countdown

    mode = "DRY RUN, launches nothing" if routines_dry() else "live"
    AppHelper.callAfter(
        show_countdown,
        f"Kai: office morning ({mode})",
        "Opens Antigravity IDE and starts /good-morning. Press Cancel to stop it.",
        seconds,
        on_result,
    )


def routines_dry() -> bool:
    from .. import routines

    return routines.dry_run_default()


class RoutineScheduler(NSObject):
    """Checks the office-morning routine every 60 s and shortly after wake.
    Gating is cheap and runs first; arp/ipconfig only run when all else says go."""

    def start(self) -> None:
        from AppKit import NSWorkspace

        from .. import routines

        known = routines.load_office_macs(config.brain_root())
        mode = "dry" if routines.dry_run_default() else "live"
        state = "on" if routines.routines_enabled() else "OFF (routines-off flag)"
        print(f"routines: scheduler {state}, mode={mode}, office-known={len(known)}", flush=True)

        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            ROUTINE_CHECK_INTERVAL_SECONDS, self, "checkRoutine:", None, True
        )
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self, "didWake:", "NSWorkspaceDidWakeNotification", None
        )

    def didWake_(self, note) -> None:
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            WAKE_SETTLE_SECONDS, self, "checkRoutine:", None, False
        )

    def checkRoutine_(self, timer) -> None:
        threading.Thread(target=self._maybe_run, daemon=True).start()

    def _maybe_run(self) -> None:
        from .. import routines

        if not routines.routines_enabled():
            return
        try:
            env = routines.build_env(
                config.brain_root(), config.state_dir(), _main_thread_countdown,
                dry_run=routines.dry_run_default(),
            )
            outcome = routines.run_morning(datetime.now(), env)
            # log anything that is not a routine non-event, once per change (ticks run every 60 s)
            if not routines.is_quiet(outcome) and outcome != getattr(self, "_last_logged", None):
                self._last_logged = outcome
                print(f"routines: {datetime.now():%Y-%m-%d %H:%M} office morning -> {outcome} "
                      f"(mode={'dry' if env.dry_run else 'live'})", flush=True)
        except Exception as exc:  # never fatal to agentd
            print(f"routines error: {exc}", flush=True)
            try:
                routines.journal(config.brain_root(), datetime.now(), f"office morning: scheduler error: {exc}")
            except Exception:
                pass
