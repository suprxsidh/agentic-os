"""Smoke test for block 3: a relay nudge makes the Mac drain at once (no timer)."""
import threading
import time
from types import SimpleNamespace

from agentic_os import phone_link


def test_nudge_drains_within_2s(harness, monkeypatch):
    direct = SimpleNamespace(url=f"http://127.0.0.1:{harness.relay.port}")
    harness.proxy = direct  # WebSocket cannot go through the plain HTTP proxy
    env = harness.env("direct")
    env.pair()
    for k in ("PHONE_RELAY_URL", "AGENTIC_PHONE_DIR", "PHONE_LOG_PATH"):
        monkeypatch.setenv(k, env.env[k])
    drained, calls = [], []

    def on_nudge():
        phone_link.drain(runner=lambda t: calls.append(t) or (True, "Volume set to 30.", "volume 30, done"))
        drained.append(time.monotonic())

    stop = threading.Event()
    states = []
    t = threading.Thread(target=phone_link.listen_forever, args=(on_nudge, states.append, stop), daemon=True)
    t.start()
    end = time.time() + 10
    while "connected" not in states and time.time() < end:
        time.sleep(0.1)
    assert "connected" in states
    t0 = time.monotonic()
    r = env.phone("command", "--text", "volume 30")
    assert r.returncode == 0, r.stdout + r.stderr
    end = time.time() + 10
    while not drained and time.time() < end:
        time.sleep(0.05)
    print(f"nudge to drain: {drained[0] - t0:.2f} s" if drained else "no drain")
    stop.set()
    assert drained and drained[0] - t0 < 2.0, (drained, t0)
    assert calls == ["volume 30"]
    out = env.phone("wait", "--timeout", "10").stdout
    assert "say=volume 30, done" in out
