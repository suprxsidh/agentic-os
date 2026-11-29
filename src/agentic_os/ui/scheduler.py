# src/agentic_os/ui/scheduler.py
from __future__ import annotations

import threading
import time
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
STARTUP_CHECK_SECONDS = 10.0


def _main_thread_countdown(seconds, on_result) -> None:
    from PyObjCTools import AppHelper

    from .countdown import show_countdown

    mode = "DRY RUN, launches nothing" if routines_dry() else "live"
    AppHelper.callAfter(
        show_countdown,
        f"Kai: office morning ({mode})",
        "Opens OpenVPN Connect and Antigravity IDE and starts /good-morning. Press Cancel to stop it.",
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
        # First check soon after login. If Wi-Fi is not up yet it says "not-office"
        # and the 60 s timer retries.
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            STARTUP_CHECK_SECONDS, self, "checkRoutine:", None, False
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


ACTIVITY_POLL_SECONDS = 15.0
PLACE_READ_SECONDS = 60.0


class ActivityScheduler(NSObject):
    """Kai recorder + office volume rule. A 15 s timer polls audio on a thread;
    place is read every 60 s and must match on 2 reads in a row before the rule acts.
    Logs app names and categories only, never window titles. Never fatal to agentd."""

    def start(self) -> None:
        import time

        from AppKit import NSWorkspace

        self._busy = False
        self._prev_snap = None
        self._place_reads: list[str] = []
        self._last_place_read = 0.0
        self._last_logged: dict = {}
        self._last_app = None
        self._last_prune = None
        self._clock = time.monotonic

        nc = NSWorkspace.sharedWorkspace().notificationCenter()
        nc.addObserver_selector_name_object_(
            self, "appActivated:", "NSWorkspaceDidActivateApplicationNotification", None)
        nc.addObserver_selector_name_object_(
            self, "willSleepActivity:", "NSWorkspaceWillSleepNotification", None)
        nc.addObserver_selector_name_object_(
            self, "didWakeActivity:", "NSWorkspaceDidWakeNotification", None)
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            ACTIVITY_POLL_SECONDS, self, "pollActivity:", None, True)
        print("activity: recorder started", flush=True)

    def appActivated_(self, note) -> None:
        try:
            app = note.userInfo()["NSWorkspaceApplicationKey"]
            name = str(app.localizedName() or "")
            if not name or name == self._last_app:
                return
            self._last_app = name
            from .. import activity

            self._log_event("app", name=name, category=activity.categorize(name))
        except Exception as exc:
            print(f"activity error (app): {exc}", flush=True)

    def willSleepActivity_(self, note) -> None:
        self._log_event("sleep")

    def didWakeActivity_(self, note) -> None:
        self._place_reads = []  # pre-sleep place is stale
        self._log_event("wake")

    def pollActivity_(self, timer) -> None:
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._poll_once, daemon=True).start()

    def _log_event(self, kind: str, **fields) -> None:
        try:
            from .. import activity

            activity.append_event(config.brain_root(), datetime.now(), kind, **fields)
        except Exception as exc:
            print(f"activity error (log {kind}): {exc}", flush=True)

    def _log_change(self, kind: str, value, **fields) -> None:
        if self._last_logged.get(kind) != value:
            self._last_logged[kind] = value
            self._log_event(kind, value=value, **fields)

    def _poll_once(self) -> None:
        try:
            self._poll_body()
        except Exception as exc:  # never fatal to agentd
            print(f"activity error: {exc}", flush=True)
        finally:
            self._busy = False

    def _poll_body(self) -> None:
        from dataclasses import replace

        from .. import activity, audio, office, places, volume_rule

        root = config.brain_root()
        now = datetime.now()

        if self._last_prune != now.date():
            activity.prune(root, now.date())
            self._last_prune = now.date()

        if self._clock() - self._last_place_read >= PLACE_READ_SECONDS or not self._place_reads:
            self._last_place_read = self._clock()
            self._place_reads = (self._place_reads + [
                places.current_place(office.current_fingerprints(), root)])[-2:]
        place = self._place_reads[-1]
        stable = len(self._place_reads) == 2 and self._place_reads[0] == place

        state = audio.read_audio(root)
        self._log_change("place", place)
        if state is None:
            return
        self._log_change("audio_device", state.device, headphones=state.headphones)
        self._log_change("volume", state.volume)
        self._log_change("mute", state.muted)
        if not stable:
            return

        cur = volume_rule.Snapshot(place, state.headphones, state.muted, state.volume)
        rule = volume_rule.load_rule(root, now.date())
        proposed, action, events = volume_rule.step(rule, self._prev_snap, cur, stable, now)
        if action:
            try:
                audio.set_muted(action == "mute")
            except Exception as exc:
                print(f"activity error (set_muted): {exc}", flush=True)
                self._log_event("rule_error", action=action, error=str(exc)[:200])
                return  # counters and snapshot stay unchanged
            cur = replace(cur, muted=(action == "mute"))
        volume_rule.save_rule(root, proposed)
        for ev in events:
            fields = {k: v for k, v in ev.items() if k != "kind"}
            self._log_event(ev["kind"], **fields)
        self._prev_snap = cur


MANAGER_CHECK_SECONDS = 300.0


def room_is_open() -> bool:
    """True when the Kai meeting room is the frontmost app. Any failure counts as closed."""
    try:
        from AppKit import NSWorkspace

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return bool(app) and str(app.localizedName() or "") == "KaiMeetingRoom"
    except Exception:
        return False


def _inbox_tick(root, now, notify=None, is_room_open=None, present_fn=None) -> list[str]:
    """Expire small doubts, then one batched ping if allowed. Never fatal to the tick."""
    try:
        from .. import inbox, meeting, presence

        inbox.expire_due(root, now)  # small doubts take their default even when he is away
        if not (present_fn or presence.is_present)():
            return []
        return meeting.inbox_ping(root, now, notify or digest.send_notification,
                                  is_room_open or room_is_open)
    except Exception as exc:
        print(f"inbox error: {exc}", flush=True)
        return []


def _evening_tick(root, now, notify=None, is_room_open=None, present_fn=None) -> bool:
    """"Kai: tonight" nudge: weekday 21:00-23:30, room not opened today, inbox ping budget.
    Runs before the inbox ping so one notification can carry both. Never fatal to the tick."""
    try:
        from .. import evening, presence

        if not (present_fn or presence.is_present)():
            return False
        return evening.nudge(root, now, notify or digest.send_notification, is_room_open or room_is_open)
    except Exception as exc:
        print(f"evening error: {exc}", flush=True)
        return False


def _release_tick(root, now) -> list:
    """Push reminder: at most once a day, adds inbox items. Never fatal to the tick."""
    try:
        from .. import release

        return release.daily(root, now)
    except Exception as exc:
        print(f"release error: {exc}", flush=True)
        return []


class ManagerScheduler(NSObject):
    """Kai project managers, notify only. A 5 min timer runs the zero-LLM heartbeat on a
    thread. The provider is called only when a manager is due. Never fatal to agentd."""

    def start(self) -> None:
        from AppKit import NSWorkspace
        from Foundation import NSDistributedNotificationCenter

        self._busy = False
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            MANAGER_CHECK_SECONDS, self, "checkManagers:", None, True)
        # Wake and unlock: tick at once, so a waiting reminder shows when he sits down.
        nc = NSWorkspace.sharedWorkspace().notificationCenter()
        nc.addObserver_selector_name_object_(
            self, "managersDidWake:", "NSWorkspaceDidWakeNotification", None)
        nc.addObserver_selector_name_object_(
            self, "managersDidWake:", "NSWorkspaceScreensDidWakeNotification", None)
        NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, "managersDidWake:", "com.apple.screenIsUnlocked", None)
        print("managers: heartbeat started (also on wake and unlock)", flush=True)

    def checkManagers_(self, timer) -> None:
        self._start_tick()

    def managersDidWake_(self, note) -> None:
        self._start_tick()

    def _start_tick(self) -> None:
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._run_tick, daemon=True).start()

    def _run_tick(self) -> None:
        try:
            from .. import managers, office, places

            def get_chain():
                from ..providers.chain import ProviderChain
                from ..providers.config import provider_chain_config

                config.load_env()
                return ProviderChain(provider_chain_config())

            from .. import phone_link

            root = config.brain_root()
            managers.tick(
                root, datetime.now(), get_chain, digest.send_notification,
                lambda: places.current_place(office.current_fingerprints(), root),
                nudge_send_card=phone_link.send_nudge_card)
            _release_tick(root, datetime.now())
            _evening_tick(root, datetime.now())
            _inbox_tick(root, datetime.now())
        except Exception as exc:  # never fatal to agentd
            print(f"managers error: {exc}", flush=True)
        finally:
            self._busy = False


PHONE_DRAIN_SECONDS = 10.0  # fallback drain while the relay socket is down
PHONE_DRAIN_CONNECTED_SECONDS = 60.0  # socket up: nudges arrive at once, so the timer only backstops
PHONE_WAKE_DELAYS = (15.0, 45.0)  # Wi-Fi can take a while after wake; try twice


def phone_drain_due(connected: bool, since_last: float) -> bool:
    """Timer ticks drain every 10 s while the relay socket is down, every 60 s while it is up."""
    return since_last >= (PHONE_DRAIN_CONNECTED_SECONDS if connected else PHONE_DRAIN_SECONDS) - 1.0


def phone_tick_line(result, last_line):
    """Log text for one phone tick, or None when there is nothing new to say.
    Errors print once per change; a received message always prints."""
    if result is None:
        return None
    if "error" in result:
        line = f"phone: drain failed: {result['error']}"
        return None if line == last_line else line
    if result.get("received") or result.get("rejected") or result.get("alerts"):
        return (f"phone: received {result['received']}, pongs {result['pongs']}, "
                f"commands {result.get('commands', 0)}, "
                f"rejected {result['rejected']}, expired {result['expired']}"
                + (f", alerts {result['alerts']}" if result.get("alerts") else ""))
    return "phone: ok" if last_line and last_line.startswith("phone: drain failed") else None


class PhoneScheduler(NSObject):
    """Drains the phone relay every 10 s and shortly after wake (zero LLM)."""

    def start(self) -> None:
        from AppKit import NSWorkspace

        self._last_line = None
        self._lock = threading.Lock()
        self._connected = False
        self._last_drain = 0.0
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            PHONE_DRAIN_SECONDS, self, "phoneTimer:", None, True
        )
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self, "phoneDidWake:", "NSWorkspaceDidWakeNotification", None
        )
        print("phone: drain every 10 s (60 s while relay socket is up), on wake and on relay nudge", flush=True)
        self.checkPhone_(None)
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        """Relay nudge: drain at once. State changes are logged; the 10 s timer stays as fallback."""
        try:
            from .. import phone_link

            config.load_env()
            phone_link.listen_forever(
                lambda: self.checkPhone_(None),
                on_state=self._on_listen_state)
        except Exception as exc:  # never fatal to agentd
            print(f"phone listen error: {exc}", flush=True)

    def _on_listen_state(self, state: str) -> None:
        self._connected = state == "connected"
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} phone listen: {state}", flush=True)

    def phoneTimer_(self, timer) -> None:
        if phone_drain_due(self._connected, time.monotonic() - self._last_drain):
            self.checkPhone_(None)

    def phoneDidWake_(self, note) -> None:
        for delay in PHONE_WAKE_DELAYS:
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                delay, self, "checkPhone:", None, False
            )

    def checkPhone_(self, timer) -> None:
        threading.Thread(target=self._drain_once, daemon=True).start()

    def _drain_once(self) -> None:
        from .. import phone_link

        if not self._lock.acquire(blocking=False):
            return  # a tick is still running (slow network)
        try:
            self._last_drain = time.monotonic()
            config.load_env()
            line = phone_tick_line(phone_link.tick(), self._last_line)
            try:
                from .. import claude_alerts
                claude_alerts.poll()  # never raises
            except Exception as exc:
                print(f"phone alerts error: {exc}", flush=True)
            if line:
                self._last_line = line
                print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}", flush=True)
        except Exception as exc:  # never fatal to agentd
            print(f"phone error: {exc}", flush=True)
        finally:
            self._lock.release()
