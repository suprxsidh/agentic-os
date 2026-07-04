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
