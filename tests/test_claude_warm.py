import json

import pytest

from agentic_os.providers import ChatMessage
from agentic_os.providers.claude_cli_adapter import ClaudeCliAdapter
from agentic_os.providers.claude_warm import WarmClaude, WarmError
from agentic_os.providers.config import ProviderConfig

CFG = ProviderConfig(name="claude_cli", api_key="", model_cheap="haiku", model_smart="sonnet")


class FakeProc:
    def __init__(self, answers=None, hang=False, die=False):
        self.writes, self.killed, self.hang, self.die = [], False, hang, die
        self.answers = answers if answers is not None else []
        self.lines: list[str] = []

    def write(self, line):
        self.writes.append(line)
        if self.die:
            raise BrokenPipeError
        n = len(self.writes)
        text = self.answers[n - 1] if n <= len(self.answers) else f"ok{n}"
        if not self.hang:
            self.lines += [json.dumps({"type": "system"}),
                           json.dumps({"type": "result", "is_error": False, "result": text})]

    def readline(self, timeout):
        return self.lines.pop(0) if self.lines else None  # None = timed out

    def alive(self):
        return not self.killed

    def kill(self):
        self.killed = True


class FakeTimer:
    def __init__(self, interval, fn):
        self.interval, self.fn, self.cancelled, self.started = interval, fn, False, False
        self.daemon = True

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


def make(procs=None, **kw):
    procs = procs if procs is not None else []
    spawned, timers = [], []

    def spawn(argv, cwd, env):
        p = procs.pop(0) if procs else FakeProc()
        spawned.append((argv, p))
        return p

    def timer(interval, fn):
        t = FakeTimer(interval, fn)
        timers.append(t)
        return t

    w = WarmClaude(spawn=spawn, timer_factory=timer, background=lambda fn: fn(), **kw)
    return w, spawned, timers


def test_each_command_gets_a_fresh_process():
    """H1: turn 2 must not run in the process that saw turn 1."""
    w, spawned, _ = make()
    assert w.ask("haiku", "SYS", "one", 5) == "ok1"
    assert w.ask("haiku", "SYS", "two", 5) == "ok1"  # a fresh process answers its first message
    for _, p in spawned:
        assert len(p.writes) <= 1  # no process ever saw two commands
    assert spawned[0][1].killed
    argv = spawned[0][0]
    assert argv[:2] == ["claude", "-p"]
    assert argv[argv.index("--input-format") + 1] == "stream-json"
    assert argv[argv.index("--system-prompt") + 1] == "SYS"
    assert argv[argv.index("--model") + 1] == "haiku"
    assert json.loads(spawned[1][1].writes[0])["message"]["content"] == "two"


def test_next_process_starts_ready_after_answer():
    w, spawned, _ = make()
    w.ask("haiku", "SYS", "one", 5)
    assert len(spawned) == 2 and spawned[1][1].writes == [] and not spawned[1][1].killed
    w.ask("haiku", "SYS", "two", 5)
    assert len(spawned) == 3  # the ready one was used, a new one is ready again


def test_two_system_prompts_keep_two_warm_processes():
    """L6: another caller's system prompt must not kill the hands process."""
    w, spawned, _ = make()
    w.ask("haiku", "HANDS", "a", 5)
    w.ask("haiku", "ROOM", "b", 5)
    n = len(spawned)
    ready_hands = [p for argv, p in spawned if argv[argv.index("--system-prompt") + 1] == "HANDS"][-1]
    assert not ready_hands.killed
    w.ask("haiku", "HANDS", "c", 5)
    assert ready_hands.writes and len(spawned) == n + 1  # reused with no start-up, one new refill


def test_at_most_two_keys_stay_warm():
    w, spawned, _ = make()
    for sysname in ("A", "B", "C"):
        w.ask("haiku", sysname, "x", 5)
    alive = [p for _, p in spawned if not p.killed]
    assert len(alive) == 2


def test_system_change_uses_its_own_prompt():
    w, spawned, _ = make()
    w.ask("haiku", "A", "x", 5)
    w.ask("haiku", "B", "x", 5)
    assert spawned[2][0][spawned[2][0].index("--system-prompt") + 1] == "B"


def test_model_change_uses_its_own_process():
    w, spawned, _ = make()
    w.ask("haiku", "A", "x", 5)
    w.ask("sonnet", "A", "x", 5)
    assert spawned[2][0][spawned[2][0].index("--model") + 1] == "sonnet"


def test_idle_timer_is_single_and_quits_all_processes():
    w, spawned, timers = make(idle_s=600)
    w.ask("haiku", "A", "x", 5)
    w.ask("haiku", "A", "y", 5)
    assert [t.cancelled for t in timers] == [True, False]  # each command replaces the one timer
    assert timers[-1].interval == 600 and timers[-1].started
    timers[-1].fn()
    assert all(p.killed for _, p in spawned)
    n = len(spawned)
    w.ask("haiku", "A", "z", 5)  # restarts on demand
    assert len(spawned) > n


def test_timeout_kills_and_raises():
    w, spawned, _ = make([FakeProc(hang=True)])
    with pytest.raises(WarmError):
        w.ask("haiku", "A", "x", 0.1)
    assert spawned[0][1].killed
    assert w.ask("haiku", "A", "y", 5) == "ok1"  # a fresh process next time


def test_error_result_raises():
    p = FakeProc()
    p.write = lambda line: (p.writes.append(line), p.lines.append(json.dumps(
        {"type": "result", "is_error": True, "result": "boom"})))
    w, _, _ = make([p])
    with pytest.raises(WarmError):
        w.ask("haiku", "A", "x", 5)
    assert p.killed


def test_broken_pipe_raises_and_dead_process_is_replaced():
    w, spawned, _ = make([FakeProc(die=True)])
    with pytest.raises(WarmError):
        w.ask("haiku", "A", "x", 5)
    assert w.ask("haiku", "A", "y", 5) == "ok1"
    p = FakeProc()
    w2, sp2, _ = make([p])
    w2.ask("haiku", "A", "x", 5)
    sp2[1][1].killed = True  # the ready process died between commands
    w2.ask("haiku", "A", "y", 5)
    assert len(sp2) == 4


def test_spawn_failure_raises_warm_error():
    def bad(argv, cwd, env):
        raise FileNotFoundError

    w = WarmClaude(spawn=bad, timer_factory=FakeTimer)
    with pytest.raises(WarmError):
        w.ask("haiku", "A", "x", 5)


# ---- adapter wiring ----
class ColdRunner:
    def __init__(self):
        self.calls = 0

    def __call__(self, argv, **kw):
        self.calls += 1
        from types import SimpleNamespace
        return SimpleNamespace(stdout=json.dumps({"is_error": False, "result": "cold"}), stderr="", returncode=0)


class StubWarm:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls = result, exc, []

    def ask(self, model, system, text, timeout):
        self.calls.append((model, system, text))
        if self.exc:
            raise self.exc
        return self.result


MSGS = [ChatMessage("user", "hi")]


def test_adapter_uses_warm_for_cheap_single_message():
    cold, warm = ColdRunner(), StubWarm("warm")
    a = ClaudeCliAdapter(CFG, runner=cold, warm=warm)
    assert a.complete("cheap", "S", MSGS) == "warm"
    assert warm.calls == [("haiku", "S", "hi")] and cold.calls == 0


def test_adapter_smart_and_multi_message_go_cold():
    cold, warm = ColdRunner(), StubWarm("warm")
    a = ClaudeCliAdapter(CFG, runner=cold, warm=warm)
    assert a.complete("smart", "S", MSGS) == "cold"
    assert a.complete("cheap", "S", MSGS + MSGS) == "cold"
    assert warm.calls == []


def test_adapter_falls_back_cold_and_logs_on_warm_error(monkeypatch):
    import logging

    from agentic_os.providers import claude_cli_adapter

    seen = []

    class L(logging.Logger):
        def warning(self, msg, *a, **k):
            seen.append(msg % a)

    monkeypatch.setattr(claude_cli_adapter, "get_logger", lambda: L("t"))
    cold, warm = ColdRunner(), StubWarm(exc=WarmError("timeout"))
    a = ClaudeCliAdapter(CFG, runner=cold, warm=warm)
    assert a.complete("cheap", "S", MSGS) == "cold"
    assert cold.calls == 1
    assert any("warm" in m and "timeout" in m for m in seen)


def test_adapter_falls_back_on_any_warm_exception():
    cold = ColdRunner()
    a = ClaudeCliAdapter(CFG, runner=cold, warm=StubWarm(exc=RuntimeError("x")))
    assert a.complete("cheap", "S", MSGS) == "cold"


def test_adapter_empty_warm_reply_falls_back():
    cold = ColdRunner()
    a = ClaudeCliAdapter(CFG, runner=cold, warm=StubWarm("  "))
    assert a.complete("cheap", "S", MSGS) == "cold"


def test_injected_runner_without_warm_never_warms():
    cold = ColdRunner()
    assert ClaudeCliAdapter(CFG, runner=cold).complete("cheap", "S", MSGS) == "cold"


# ---- broker ----
def _short_sock():
    import tempfile
    return tempfile.mkdtemp(dir="/tmp", prefix="kw") + "/s.sock"


class EchoWarm:
    def __init__(self):
        self._on_idle = None
        self.closed = False

    def ask(self, model, system, text, timeout):
        if text == "boom":
            raise WarmError("nope")
        return f"{model}|{system}|{text}"

    def close(self):
        self.closed = True


def _start_broker(path):
    import threading
    from agentic_os.providers import claude_warm

    warm = EchoWarm()
    t = threading.Thread(target=claude_warm.serve, args=(path, warm), daemon=True)
    t.start()
    import os, time
    for _ in range(100):
        if os.path.exists(path):
            break
        time.sleep(0.02)
    return warm, t


def test_broker_roundtrip_error_and_idle_exit():
    import os
    from agentic_os.providers.claude_warm import BrokerClient

    path = _short_sock()
    warm, t = _start_broker(path)
    c = BrokerClient(path=path, spawn_broker=lambda: pytest.fail("must not spawn"))
    assert c.ask("haiku", "S", "hi", 5) == "haiku|S|hi"
    with pytest.raises(WarmError, match="nope"):
        c.ask("haiku", "S", "boom", 5)
    warm._on_idle()  # what the idle timer does
    t.join(3)
    assert not t.is_alive() and warm.closed and not os.path.exists(path)


def test_client_spawns_broker_when_none_listening():
    from agentic_os.providers.claude_warm import BrokerClient

    path = _short_sock()
    started = []
    c = BrokerClient(path=path, spawn_broker=lambda: started.append(_start_broker(path)), start_wait_s=3)
    assert c.ask("haiku", "S", "x", 5) == "haiku|S|x"
    assert len(started) == 1
    started[0][0]._on_idle()


def test_client_raises_when_broker_never_starts():
    from agentic_os.providers.claude_warm import BrokerClient

    c = BrokerClient(path=_short_sock(), spawn_broker=lambda: None, start_wait_s=0.2)
    with pytest.raises(WarmError):
        c.ask("haiku", "S", "x", 1)


def test_idle_quit_calls_on_idle():
    hits = []
    w, _, timers = make(on_idle=lambda: hits.append(1))
    w.ask("haiku", "A", "x", 5)
    timers[-1].fn()
    assert hits == [1]


# ---- prewarm (listening ping / Mac mic open) ----
def test_prewarm_starts_one_ready_process_and_ask_uses_it():
    w, spawned, _ = make()
    w.prewarm("haiku", "SYS")
    assert len(spawned) == 1 and spawned[0][1].writes == []
    w.prewarm("haiku", "SYS")  # already ready: no second spawn
    assert len(spawned) == 1
    w.ask("haiku", "SYS", "go", 5)
    assert len(spawned[0][1].writes) == 1  # the prewarmed process answered


def test_prewarm_arms_idle_timer():
    w, _, timers = make()
    w.prewarm("haiku", "SYS")
    assert timers and timers[-1].started


def test_broker_warm_op_and_client_warm():
    from agentic_os.providers.claude_warm import BrokerClient

    path = _short_sock()
    warm, t = _start_broker(path)
    warmed = []
    warm.prewarm = lambda m, s: warmed.append((m, s))
    c = BrokerClient(path=path, spawn_broker=lambda: pytest.fail("must not spawn"))
    assert c.warm("haiku", "S") is True
    assert warmed == [("haiku", "S")]
    warm._on_idle()
    t.join(3)


def test_client_warm_never_raises_when_broker_cannot_start():
    from agentic_os.providers.claude_warm import BrokerClient

    c = BrokerClient(path=_short_sock(), spawn_broker=lambda: None, start_wait_s=0.1)
    assert c.warm("haiku", "S") is False
