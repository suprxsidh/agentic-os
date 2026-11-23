"""Step 5 of docs/superpowers/specs/2026-11-20-kai-generic-fixes.md: one utterance runs once.

Interfaces these tests expect (the implementer must match them):
- hands.run(text, utterance_id: str | None = None) -> int. The CLI passes the dictation or phone message id.
  When None, nothing is deduped (M8: "next" twice, volume up twice, must each run).
- Lock file: config.state_dir() / "hands.lock" (tests set env AGENTIC_STATE). run() takes it before
  hands_trace.start, so two runs never share the trace state. It is released in a finally block.
  A crash, or a file left behind by a dead process, must never block the next run for more than 30 s.
  Tests leave a file with a dead pid and a 60 s old mtime and expect the next run to go ahead at once.
- hands.DEDUPE_WINDOW_S = 10 and hands.LOCK_WAIT_S = 30 (module constants).
- hands.DEDUPE_CLOCK: callable returning seconds (default time.time). The "same id seen at" time must
  come from it and be stored on disk in the state dir, so tests can move time with a fake clock.
- A refused duplicate: run returns 0, runs no tool, prints no "Did:" line, and writes a "result" row in
  HANDS_LOG with "duplicate": true and "outcome": "duplicate".
- A different utterance waits for the lock (up to LOCK_WAIT_S) and then runs.
"""
import json
import os
import threading
import time

import pytest

from agentic_os import hands, hands_tools, mac_apps


def reply(*steps):
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": "",
                       "actions_heard": len(steps)})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.delenv("HANDS_STUB_REPLY", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))

    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(hands_tools._launcher, "wezterm_launch", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("subprocess in hands"))
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: None)
    monkeypatch.setattr(hands, "VERIFY", {}, raising=False)
    # the model opens the app named in the text: "open A" -> open_app A
    monkeypatch.setattr(hands, "model_call", lambda tier, system, user: reply(
        ("open_app", {"name": user.split()[-1]})))
    clock = {"t": 1000.0}
    monkeypatch.setattr(hands, "DEDUPE_CLOCK", lambda: clock["t"], raising=False)
    ran = {"log": [], "delay": 0.0}

    def fake_open(args):
        ran["log"].append(("start", args["name"]))
        time.sleep(ran["delay"])
        ran["log"].append(("end", args["name"]))
        return f"opened {args['name']}"
    monkeypatch.setitem(hands.REGISTRY, "open_app", (hands.REGISTRY["open_app"][0], fake_open))
    return {"tmp": tmp_path, "clock": clock, "ran": ran}


def starts(env):
    return [n for kind, n in env["ran"]["log"] if kind == "start"]


def result_rows(env):
    p = env["tmp"] / "hands_log.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [r for r in rows if r.get("kind") == "result"]


def test_same_id_one_second_apart_runs_once(env, capsys):
    assert hands.run("open Sonora", utterance_id="msg-1") == 0
    env["clock"]["t"] += 1
    assert hands.run("open Sonora", utterance_id="msg-1") == 0
    assert starts(env) == ["Sonora"]
    dup = [r for r in result_rows(env) if r.get("duplicate")]
    assert len(dup) == 1 and dup[0]["outcome"] == "duplicate"
    assert capsys.readouterr().out.count("Did:") == 1


def test_same_text_after_eleven_seconds_runs_twice(env):
    hands.run("open Sonora", utterance_id="msg-1")
    env["clock"]["t"] += 11
    hands.run("open Sonora", utterance_id="msg-2")
    assert starts(env) == ["Sonora", "Sonora"]
    assert not [r for r in result_rows(env) if r.get("duplicate")]


def test_same_id_after_window_runs_again(env):
    hands.run("open Sonora", utterance_id="msg-1")
    env["clock"]["t"] += 11
    hands.run("open Sonora", utterance_id="msg-1")
    assert starts(env) == ["Sonora", "Sonora"]


def test_no_id_means_no_dedupe(env):
    """M8: without a caller id the same words run each time, even 1 s apart."""
    hands.run("open Sonora")
    env["clock"]["t"] += 1
    hands.run("open Sonora")
    env["clock"]["t"] += 1
    hands.run("open Sonora")
    assert starts(env) == ["Sonora", "Sonora", "Sonora"]
    assert not [r for r in result_rows(env) if r.get("duplicate")]


def test_same_text_from_phone_is_another_utterance(env, monkeypatch):
    hands.run("open Sonora")
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    env["clock"]["t"] += 1
    hands.run("open Sonora")
    assert starts(env) == ["Sonora", "Sonora"]


def test_different_ids_same_text_both_run(env):
    hands.run("open Sonora", utterance_id="a")
    env["clock"]["t"] += 1
    hands.run("open Sonora", utterance_id="b")
    assert starts(env) == ["Sonora", "Sonora"]


def test_different_texts_one_second_apart_both_run(env):
    hands.run("open Sonora")
    env["clock"]["t"] += 1
    hands.run("open Arc")
    assert starts(env) == ["Sonora", "Arc"]


def test_two_different_texts_at_once_run_one_after_the_other(env):
    env["ran"]["delay"] = 0.3
    threads = [threading.Thread(target=hands.run, args=(t,)) for t in ("open Sonora", "open Arc")]
    t0 = time.monotonic()
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert not any(t.is_alive() for t in threads)
    log = env["ran"]["log"]
    assert sorted(starts(env)) == ["Arc", "Sonora"]
    first = log[0][1]
    assert log[:2] == [("start", first), ("end", first)], f"runs overlapped: {log}"
    assert time.monotonic() - t0 >= 0.55  # serial, not parallel
    rows = result_rows(env)
    assert sorted(r["text"] for r in rows) == ["open Arc", "open Sonora"]  # trace rows not mixed up
    assert all(r["rc"] == 0 and len(r["steps"]) == 1 for r in rows)


def test_same_id_at_once_runs_once(env):
    env["ran"]["delay"] = 0.3
    threads = [threading.Thread(target=hands.run, args=("open Sonora", "msg-9")) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert starts(env) == ["Sonora"]
    assert len([r for r in result_rows(env) if r.get("duplicate")]) == 1


def test_crash_then_next_run_goes_ahead(env, monkeypatch):
    real = hands.REGISTRY["open_app"]

    def crash(args):
        raise KeyboardInterrupt
    monkeypatch.setitem(hands.REGISTRY, "open_app", (real[0], crash))
    with pytest.raises(KeyboardInterrupt):
        hands.run("open Sonora", utterance_id="crash-1")
    monkeypatch.setitem(hands.REGISTRY, "open_app", real)
    t0 = time.monotonic()
    assert hands.run("open Arc", utterance_id="after-crash") == 0
    assert time.monotonic() - t0 < 5
    assert starts(env)[-1] == "Arc"


def test_lock_file_left_by_dead_process_does_not_block(env):
    lock = env["tmp"] / "state" / "hands.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("999999")  # a process id that is not running
    old = time.time() - 60
    os.utime(lock, (old, old))
    t0 = time.monotonic()
    assert hands.run("open Sonora", utterance_id="after-stale") == 0
    assert time.monotonic() - t0 < 5
    assert starts(env) == ["Sonora"]


def test_lock_path_is_in_state_dir(env):
    hands.run("open Sonora", utterance_id="x")
    state = env["tmp"] / "state"
    assert state.is_dir()
    assert hasattr(hands, "DEDUPE_WINDOW_S") and hands.DEDUPE_WINDOW_S == 10
    assert hasattr(hands, "LOCK_WAIT_S") and hands.LOCK_WAIT_S == 30
