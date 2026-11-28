"""Shared stage file for jobs: one JSON file per job in run-status."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".claude" / "run-status"
HISTORY = "history.jsonl"
RESULTS = ("done", "failed", "stopped")


def _write(root: Path, key: str, state: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=root, prefix=f".{key}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, root / f"{key}.json")
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load(root: Path, key: str) -> dict | None:
    try:
        state = json.loads((root / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or not isinstance(state.get("events"), list):
        return None
    return state


def _history_rows(root: Path, kind: str, stage: str) -> list[int]:
    try:
        lines = (root / HISTORY).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    secs: list[int] = []
    for line in lines:
        try:
            row = json.loads(line)
            if row["kind"] == kind and row["stage"] == stage:
                secs.append(int(row["secs"]))
        except (ValueError, KeyError, TypeError):
            continue
    return secs


def usual(root: Path, kind: str, stage: str) -> list[int] | None:
    last = _history_rows(root, kind, stage)[-5:]
    if len(last) < 3:
        return None
    return [min(last), max(last)]


def _append_history(root: Path, kind: str, stage: str, secs: int) -> None:
    root.mkdir(parents=True, exist_ok=True)
    row = {"kind": kind, "stage": stage, "secs": max(0, int(secs))}
    with open(root / HISTORY, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def start(root: Path, key: str, kind: str, label: str, stages: list[str],
          first_stage: str, now: float) -> dict:
    stages = list(stages)
    if stages and first_stage not in stages:
        stages.append(first_stage)
    state = {
        "v": 1, "kind": kind, "label": label, "stages": stages,
        "events": [{"stage": first_stage, "at": int(now),
                    "usual": usual(root, kind, first_stage)}],
        "result": None,
    }
    _write(root, key, state)
    return state


def move(root: Path, key: str, stage: str, now: float) -> dict:
    state = load(root, key)
    if state is None or not state["events"] or state.get("result"):
        return state or {}
    last = state["events"][-1]
    if last["stage"] == stage:
        return state
    _append_history(root, state["kind"], last["stage"], now - last["at"])
    if state["stages"] and stage not in state["stages"]:
        state["stages"].append(stage)
    state["events"].append({"stage": stage, "at": int(now),
                            "usual": usual(root, state["kind"], stage)})
    _write(root, key, state)
    return state


def finish(root: Path, key: str, result: str, now: float) -> dict:
    if result not in RESULTS:
        raise ValueError(f"result must be one of {RESULTS}")
    state = load(root, key)
    if state is None or not state["events"]:
        return state or {}
    if state.get("result"):
        return state
    last = state["events"][-1]
    _append_history(root, state["kind"], last["stage"], now - last["at"])
    state["result"] = result
    _write(root, key, state)
    return state


def display(state: dict, now: float) -> str:
    last = state["events"][-1]
    stage = last["stage"]
    mins = max(0, int(now - last["at"])) // 60
    stages = state.get("stages") or []
    out = stage
    if stages and stage in stages:
        out += f" {stages.index(stage) + 1}/{len(stages)}"
    out += f", {mins} min"
    u = last.get("usual")
    if u:
        out += f", usual {u[0] // 60}-{u[1] // 60} min"
    return out


STALE_FILE_S = 30 * 60


def running_summary(root: Path, now: float, live=None) -> dict | None:
    """The newest job still running, as a small dict for the phone: label, stage, step, steps, mins and
    left (minutes left in this stage by past runs, or None). None when no job runs.
    A file with no event in the last 30 minutes is ignored. `live` (optional) is a function from a
    file key to True when its job is running or needs him now; a file it rejects is ignored."""
    best: tuple[int, dict] | None = None
    try:
        files = sorted(root.glob("*.json"))
    except OSError:
        return None
    for f in files:
        state = load(root, f.stem)
        if state is None or state.get("result") or not state["events"]:
            continue
        at = state["events"][-1].get("at")
        if not isinstance(at, int) or isinstance(at, bool):
            continue
        if now - at > STALE_FILE_S:
            continue
        if live is not None and not live(f.stem):
            continue
        if best is None or at >= best[0]:
            best = (at, state)
    if best is None:
        return None
    at, state = best
    last = state["events"][-1]
    stage = str(last.get("stage", ""))
    stages = state.get("stages") or []
    mins = max(0, int(now - at)) // 60
    left = None
    u = last.get("usual")
    if isinstance(u, list) and len(u) == 2 and all(isinstance(x, int) for x in u):
        left = max(0, (u[1] - max(0, int(now - at)) + 59) // 60)
    return {
        "label": str(state.get("label", ""))[:60], "stage": stage[:40],
        "step": stages.index(stage) + 1 if stage in stages else 0,
        "steps": len(stages), "mins": mins, "left": left,
    }


def timeline(state: dict, now: float) -> str:
    events = state["events"]
    parts = []
    for i, ev in enumerate(events):
        end = events[i + 1]["at"] if i + 1 < len(events) else now
        parts.append(f"{ev['stage']} {max(0, int(end - ev['at'])) // 60} min")
    return ", ".join(parts)
