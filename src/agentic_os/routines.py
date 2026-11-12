"""Kai routines: gating logic for the "office morning" routine.
Pure functions plus tiny file I/O. Learned office MACs and the journal live in
~/brain (portable Kai mind); per-day flags (ran/cancelled) live in state_dir."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable
from datetime import date, datetime
from pathlib import Path

from . import places

STATE_FILE = "routines_state.json"


@dataclass(frozen=True)
class Decision:
    run: bool
    reason: str


def is_workday(now: datetime) -> bool:
    return now.weekday() < 5


def at_office(current: dict[str, str], known: set[str]) -> bool:
    return any(m in known for m in current.values())


def marker_says_today(text: str | None, today: date) -> bool:
    return bool(text) and text.strip() == today.isoformat()


def decide(now: datetime, at_office: bool, marker: str | None, state: dict) -> Decision:
    today = now.date()
    if not is_workday(now):
        return Decision(False, "not-workday")
    if not at_office:
        return Decision(False, "not-office")
    if marker_says_today(marker, today):
        return Decision(False, "marker-today")
    if state.get("ran") == today.isoformat():
        return Decision(False, "ran-today")
    if state.get("cancelled") == today.isoformat():
        return Decision(False, "cancelled-today")
    return Decision(True, "go")


def load_state(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / STATE_FILE).read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def mark(state_dir: Path, key: str, day: date) -> None:
    _set(state_dir, key, day.isoformat())


def _set(state_dir: Path, key: str, value: str) -> None:
    state = load_state(state_dir)
    state[key] = value
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / STATE_FILE).write_text(json.dumps(state))


def load_office_macs(brain_root: Path) -> set[str]:
    return places.load_place_macs(brain_root, "office")


def learn_office(brain_root: Path, current: dict[str, str]) -> set[str]:
    return places.learn_place(brain_root, "office", current)


def journal(brain_root: Path, now: datetime, line: str) -> None:
    path = brain_root / "kai" / "journal" / f"{now.date().isoformat()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(f"# {now.date().isoformat()} ({now:%A})\n")
    with path.open("a") as f:
        f.write(f"- {now:%H:%M} {line}\n")


COUNTDOWN_SECONDS = 10


@dataclass
class MorningEnv:
    brain_root: Path
    state_dir: Path
    folder: Path
    marker_path: Path
    flag_path: Path  # ~/.kai/morning-go: tells the folder-open task to act
    dry_run: bool
    get_fingerprints: Callable[[], dict[str, str]]
    show_countdown: Callable[[int, Callable[[bool], None]], None]
    launch: Callable[[Path], None]
    launch_vpn: Callable[[], None] | None = None  # raises on failure; None = do not launch
    assume_office: bool = False  # testing only: skip the fingerprint check


def _read_marker(path: Path) -> str | None:
    try:
        return path.read_text()
    except OSError:
        return None


def run_morning(now: datetime, env: MorningEnv) -> str:
    """One routine check. Returns a short outcome string (also what the tick logs).
    Cheap gates run first so arp is only read when everything else says go.
    The countdown callback may fire later on another thread; the finish step
    does only quick file work and one non-blocking launch."""
    today = now.date()
    state = load_state(env.state_dir)
    marker = _read_marker(env.marker_path)
    if env.dry_run and state.get("dryran") == today.isoformat():
        return "skip:dry-ran-today"
    cheap = decide(now, True, marker, state)
    if not cheap.run:
        if cheap.reason == "cancelled-today" and state.get("cancel_skip_logged") != today.isoformat():
            journal(env.brain_root, now, "office morning: skipped, cancelled earlier today")
            mark(env.state_dir, "cancel_skip_logged", today)
        if cheap.reason == "marker-today" and state.get("skip_logged") != today.isoformat():
            journal(env.brain_root, now, "office morning: skipped, /good-morning already ran today")
            mark(env.state_dir, "skip_logged", today)
        return f"skip:{cheap.reason}"
    if not env.assume_office and not at_office(env.get_fingerprints(), load_office_macs(env.brain_root)):
        return "skip:not-office"

    outcome: list[str] = []
    tag = "dry-run" if env.dry_run else "live"
    journal(env.brain_root, now, f"office morning ({tag}): countdown started")

    def finish(cancelled: bool) -> None:
        stamp = now
        try:
            _finish(cancelled, stamp)
        finally:
            if outcome:
                record_last(env.state_dir, stamp, outcome[0], tag)

    def _finish(cancelled: bool, stamp: datetime) -> None:
        if cancelled:
            journal(env.brain_root, stamp, f"office morning ({tag}): cancelled by Suprasidh in the countdown")
            mark(env.state_dir, "dryran" if env.dry_run else "cancelled", today)
            outcome.append("cancelled")
        elif env.dry_run:
            journal(
                env.brain_root,
                stamp,
                f"office morning (dry-run): WOULD touch {env.flag_path.name}, launch OpenVPN Connect, open Antigravity IDE on "
                f"{env.folder}, then the folder task would run claude-work-no-mods \"/good-morning\". Launched nothing.",
            )
            mark(env.state_dir, "dryran", today)
            outcome.append("dry-run")
        else:
            try:
                env.flag_path.parent.mkdir(parents=True, exist_ok=True)
                env.flag_path.write_text(today.isoformat())
                if env.launch_vpn is not None:
                    try:
                        env.launch_vpn()
                        journal(env.brain_root, stamp, "office morning (live): launched OpenVPN Connect")
                    except Exception as exc:  # VPN must never break the routine
                        journal(env.brain_root, stamp, f"office morning: OpenVPN Connect did not launch ({exc})")
                env.launch(env.folder)
            except Exception as exc:
                env.flag_path.unlink(missing_ok=True)
                journal(env.brain_root, stamp, f"office morning (live): failed to launch: {exc}")
                outcome.append("failed")
                return
            journal(env.brain_root, stamp, f"office morning (live): opened Antigravity IDE on {env.folder}")
            mark(env.state_dir, "ran", today)
            outcome.append("ran")

    env.show_countdown(COUNTDOWN_SECONDS, finish)
    return outcome[0] if outcome else "countdown-showing"


QUIET = {"not-workday", "not-office", "ran-today", "dry-ran-today"}


def is_quiet(outcome: str) -> bool:
    """Outcomes that need no log line: routine non-events."""
    return outcome.startswith("skip:") and outcome[5:] in QUIET


def record_last(state_dir: Path, now: datetime, outcome: str, tag: str = "live") -> None:
    _set(state_dir, "last_run", f"{now:%Y-%m-%d %H:%M} {tag}:{outcome}")


# ---- wiring: config, switches, launcher ----
import os  # noqa: E402
import subprocess  # noqa: E402

ANTIGRAVITY_APP = "/Applications/Antigravity IDE.app"
OPENVPN_APP = "/Applications/OpenVPN Connect.app"


def kai_dir() -> Path:
    return Path(os.environ.get("KAI_HOME", str(Path.home() / ".kai")))


def morning_folder() -> Path:
    return Path(
        os.environ.get("KAI_MORNING_FOLDER", str(Path.home() / "Eagle Eye Networks" / "videosearch"))
    ).expanduser()


def routines_enabled() -> bool:
    """Off switch: create ~/.kai/routines-off (or run `agentic routines off`)."""
    return not (kai_dir() / "routines-off").exists()


def _mode_path(brain_root: Path) -> Path:
    return brain_root / "kai" / "routines-mode"


def get_mode(brain_root: Path) -> str:
    """'live' only if the file says so; anything else (missing, garbage) is 'dry'."""
    try:
        return "live" if _mode_path(brain_root).read_text().strip() == "live" else "dry"
    except OSError:
        return "dry"


def set_mode(brain_root: Path, mode: str) -> None:
    assert mode in ("live", "dry")
    _mode_path(brain_root).parent.mkdir(parents=True, exist_ok=True)
    _mode_path(brain_root).write_text(mode + "\n")


def dry_run_default() -> bool:
    """Env KAI_ROUTINES_DRYRUN (1/0) overrides; else the persistent mode file in ~/brain/kai; else dry."""
    env = os.environ.get("KAI_ROUTINES_DRYRUN")
    if env is not None:
        return env != "0"
    from . import config

    return get_mode(config.brain_root()) != "live"


def launch_openvpn() -> None:
    """Open OpenVPN Connect in the background (no focus steal). Raises with a reason on failure."""
    if not Path(OPENVPN_APP).exists():
        raise FileNotFoundError("app not found")
    r = subprocess.run(["open", "-g", "-a", OPENVPN_APP], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise RuntimeError(f"open exited {r.returncode}: {r.stderr.strip()}")


def launch_antigravity(folder: Path) -> None:
    """Open the exact app (not a fuzzy name match) on the folder. Non-blocking."""
    subprocess.Popen(["open", "-a", ANTIGRAVITY_APP, str(folder)])


def build_env(brain_root: Path, state_dir: Path, show_countdown, *, dry_run: bool,
              get_fingerprints=None, launch=None, launch_vpn=None) -> MorningEnv:
    from . import office

    folder = morning_folder()
    return MorningEnv(
        brain_root=brain_root,
        state_dir=state_dir,
        folder=folder,
        marker_path=folder / "records" / ".good-morning-last-run",
        flag_path=kai_dir() / "morning-go",
        dry_run=dry_run,
        get_fingerprints=get_fingerprints or office.current_fingerprints,
        show_countdown=show_countdown,
        launch=launch or launch_antigravity,
        launch_vpn=launch_vpn or launch_openvpn,
    )
