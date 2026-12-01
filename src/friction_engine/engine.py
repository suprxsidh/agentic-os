"""The engine loop. Runs inside the egress sandbox."""
from __future__ import annotations

import resource
import sys
import time
from pathlib import Path

from . import killswitch


def _rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024


def _log_rss(path, now: float) -> None:
    try:
        with open(path, "a") as f:
            f.write(f"{int(now)} rss_mb={_rss_mb():.0f}\n")
    except OSError:
        pass


def run(collectors, detectors, *, store, tok=None, flags_dir, now_fn=time.time,
        sleep_fn=time.sleep, poll_s=5, detect_every_s=300, window_days=14,
        max_ticks=None, offers=None, log_path=None, rss_every_s=3600):
    """Return "killed" or "max_ticks"."""
    from .events import InvalidEvent
    start = now_fn()
    last_detect = start
    last_rss = start
    ticks = 0
    while True:
        if killswitch.is_killed(flags_dir):
            return "killed"
        if max_ticks is not None and ticks >= max_ticks:
            return "max_ticks"
        ticks += 1
        now = now_fn()
        for c in collectors:
            try:
                events = c.poll(now)
            except Exception:
                continue
            for e in events or []:
                try:
                    store.append(e)
                except (InvalidEvent, Exception):
                    continue
        if now - last_detect >= detect_every_s:
            last_detect = now
            findings = []
            try:
                window = store.events(since=now - window_days * 86400)
            except Exception:
                window = []
            for name, fn in detectors.items():
                try:
                    findings.extend(fn(window, now) or [])
                except Exception:
                    continue
            del window
            if offers is not None:
                try:
                    offers.handle(findings)
                except Exception:
                    pass
        elif offers is not None and hasattr(offers, "tick"):
            try:
                offers.tick()
            except Exception:
                pass
        if log_path is not None and now - last_rss >= rss_every_s:
            last_rss = now
            _log_rss(log_path, now)
        sleep_fn(poll_s)


_DETECTORS = {
    "detect_wait": ("detect_open_loop", "detect_poll_check", "detect_converge"),
    "detect_seq": ("detect_repeat_sequence", "detect_rebuild"),
    "detect_repeat": ("detect_carry", "detect_re_type", "detect_re_query", "detect_relocate"),
}


def build_default(tok, spool_dir=None):
    """Real collectors and detector table. Imports are lazy so tests can pass fakes."""
    import importlib
    from .collect_browser import BrowserCollector
    from .collect_clip import ClipCollector
    from .collect_files import FileCollector
    from .collect_focus import FocusCollector
    from .collect_gh import GhCollector
    from .collect_shell import ShellCollector
    from .collect_whatsapp import WhatsAppCollector
    collectors = [FocusCollector(tok), BrowserCollector(tok), ClipCollector(tok),
                  FileCollector(tok), GhCollector(tok, spool_dir=spool_dir),
                  WhatsAppCollector(tok), ShellCollector(tok, spool_dir=spool_dir)]
    detectors = {}
    for mod_name, fn_names in _DETECTORS.items():
        try:
            mod = importlib.import_module(f"friction_engine.{mod_name}")
        except ImportError:
            continue
        for fn in fn_names:
            f = getattr(mod, fn, None)
            if f is not None:
                detectors[fn.removeprefix("detect_")] = f
    return collectors, detectors


def main_sandboxed(argv=None) -> int:
    from . import paths, sandbox
    from .keys import load_or_create_key
    from .offers import Offers
    from .store import Store
    from .tokens import Tokenizer
    a = list(sys.argv[1:] if argv is None else argv)
    port = int(a[a.index("--probe-port") + 1])
    base = paths.ensure_dirs()
    flags = paths.flags_dir()
    sandbox.require_sandbox(flags, port)
    store = Store(base / "events.db", load_or_create_key("store"))
    tok = Tokenizer(load_or_create_key("tokens"), on_new=store.put_token)
    tok.load(store.load_tokens())
    collectors, detectors = build_default(tok, spool_dir=paths.spool_dir())
    offers = Offers(base)
    try:
        run(collectors, detectors, store=store, tok=tok, flags_dir=flags,
            offers=offers, log_path=base / "engine.log")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main_sandboxed())
