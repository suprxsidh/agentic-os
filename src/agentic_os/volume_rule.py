"""Kai office volume rule: mute at the office unless headphones, unmute at home.
Pure logic. State lives in ~/brain/kai/rules/office-volume.json. Starts in observe
mode (logs what it would do) for 7 days, then goes live."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

OBSERVE_DAYS = 7
OVERRIDE_WINDOW = timedelta(minutes=30)


@dataclass(frozen=True)
class Snapshot:
    place: str
    headphones: bool
    muted: bool
    volume: int


def _path(brain_root: Path) -> Path:
    return brain_root / "kai" / "rules" / "office-volume.json"


def _defaults(today: date) -> dict:
    return {"version": 1, "mode": "observe", "observe_until": (today + timedelta(days=OBSERVE_DAYS)).isoformat(),
            "last_fire": None, "fires": 0, "would_fires": 0, "overrides": 0}


def save_rule(brain_root: Path, rule: dict) -> None:
    p = _path(brain_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rule, indent=2) + "\n")


def load_rule(brain_root: Path, today: date) -> dict:
    try:
        data = json.loads(_path(brain_root).read_text())
    except (OSError, ValueError, TypeError):
        data = None
    if isinstance(data, dict):
        try:
            date.fromisoformat(str(data.get("observe_until")))
            if data.get("mode") in ("observe", "live"):
                return {**_defaults(today), **data}
        except ValueError:
            pass
    rule = _defaults(today)
    save_rule(brain_root, rule)
    return rule


def _target(cur: Snapshot) -> bool | None:
    """True = want muted, False = want unmuted, None = no opinion."""
    if cur.place == "office":
        return not cur.headphones
    if cur.place == "home":
        return False
    return None


def _is_override(rule: dict, prev: Snapshot | None, cur: Snapshot, now: datetime) -> bool:
    last = rule.get("last_fire")
    if not isinstance(last, dict) or prev is None:
        return False
    if (prev.place, prev.headphones) != (cur.place, cur.headphones):
        return False
    try:
        age = now - datetime.fromisoformat(last["t"])
    except (KeyError, ValueError, TypeError):
        return False
    set_muted = last.get("action") == "mute"
    return timedelta(0) <= age <= OVERRIDE_WINDOW and prev.muted == set_muted and cur.muted != set_muted


def step(rule: dict, prev: Snapshot | None, cur: Snapshot, stable_place: bool,
         now: datetime) -> tuple[dict, str | None, list[dict]]:
    rule = dict(rule)
    events: list[dict] = []
    if rule.get("mode") == "observe" and now.date() >= date.fromisoformat(rule["observe_until"]):
        rule["mode"] = "live"
    if _is_override(rule, prev, cur, now):
        rule["overrides"] += 1
        events.append({"kind": "rule_override", "muted": cur.muted})
        return rule, None, events
    if not stable_place or (prev is not None and (prev.place, prev.headphones) == (cur.place, cur.headphones)):
        return rule, None, events
    target = _target(cur)
    if target is None or cur.muted == target:
        return rule, None, events
    action = "mute" if target else "unmute"
    if rule["mode"] != "live":
        rule["would_fires"] += 1
        events.append({"kind": "rule_would", "action": action, "place": cur.place, "headphones": cur.headphones})
        return rule, None, events
    rule["fires"] += 1
    rule["last_fire"] = {"t": now.isoformat(timespec="seconds"), "action": action}
    events.append({"kind": "rule_fired", "action": action, "place": cur.place, "headphones": cur.headphones})
    return rule, action, events
