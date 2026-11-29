"""agentd wake hook: drain lock, quiet tick, log lines, relay URL from the pair file."""
import json
import subprocess
import threading

import httpx
import pytest

from agentic_os import phone_link as pl
from agentic_os.ui.scheduler import phone_tick_line


@pytest.fixture
def mac_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(tmp_path / "mac"))
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("PHONE_RELAY_URL", raising=False)
    return tmp_path / "mac"


def _paired(mac_dir, relay="https://pair-relay.example"):
    pl._save_pair({"relay": relay, "pair_id": "p" * 32, "state": "paired",
                   "phone_sign": "x", "phone_box": "y", "send_seq": 0, "last_seen_seq": 0})


def test_tick_quiet_when_unpaired(mac_dir):
    assert pl.tick() is None


def test_tick_returns_error_and_never_raises(mac_dir, monkeypatch):
    _paired(mac_dir)
    def boom(req):
        raise httpx.ConnectError("no network", request=req)
    monkeypatch.setattr(pl, "_make_client", lambda: httpx.Client(transport=httpx.MockTransport(boom)))
    pl._reset_client()
    out = pl.tick()
    assert out and "ConnectError" in out["error"]


def test_second_drain_is_busy_while_first_holds_lock(mac_dir, monkeypatch):
    _paired(mac_dir)
    inside, release = threading.Event(), threading.Event()
    def slow(wait, *args, **kwargs):  # drain passes runner and tapper; the stub only needs the lock to be held
        inside.set()
        release.wait(5)
        return {"received": 0}
    monkeypatch.setattr(pl, "_drain_locked", slow)
    t = threading.Thread(target=pl.drain)
    t.start()
    assert inside.wait(5)
    with pytest.raises(pl.DrainBusy):
        pl.drain(block=False)
    assert pl.tick() is None  # agentd skips quietly
    release.set()
    t.join(5)
    assert pl.drain(block=False) == {"received": 0}  # lock freed after the first ends


def test_paired_calls_use_the_pair_relay_not_env(mac_dir, monkeypatch):
    _paired(mac_dir, relay="https://pair-relay.example")
    monkeypatch.setenv("PHONE_RELAY_URL", "https://stale-env.example")
    seen = []
    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(200, json={"ok": True})
    monkeypatch.setattr(pl, "_make_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    pl._reset_client()
    pl._ack(pl._paired(), 3)
    assert seen == ["https://pair-relay.example/ack"]


def test_tick_line_rules():
    assert phone_tick_line(None, None) is None
    assert phone_tick_line({"received": 0, "rejected": 0, "alerts": [], "pongs": 0, "expired": 0}, None) is None
    err = phone_tick_line({"error": "ConnectError: x"}, None)
    assert err.startswith("phone: drain failed")
    assert phone_tick_line({"error": "ConnectError: x"}, err) is None  # same error printed once
    quiet = {"received": 0, "rejected": 0, "alerts": [], "pongs": 0, "expired": 0}
    assert phone_tick_line(quiet, err) == "phone: ok"  # recovery is announced
    got = phone_tick_line({"received": 2, "rejected": 0, "alerts": [], "pongs": 2, "expired": 0}, None)
    assert "received 2" in got and "pongs 2" in got


def test_concurrent_drains_answer_one_ping_once(phone_env):
    """Real local relay: two drains at once give exactly one pong."""
    env = phone_env
    env.pair()
    assert env.phone("ping", "--text", "RACE-1").returncode == 0
    procs = [subprocess.Popen(["uv", "run", "agentic", "phone", "drain"], cwd=pl.Path(__file__).resolve().parents[2],
                              env=env.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
             for _ in range(2)]
    for p in procs:
        p.wait(60)
    rows = [json.loads(line) for line in env.log.read_text().splitlines() if line.strip()]
    pongs = [r for r in rows if r.get("kind") == "sent" and r.get("type") == "pong"]
    received = [r for r in rows if r.get("kind") == "received"]
    assert len(received) == 1 and len(pongs) == 1, rows
    w = env.phone("wait", "--timeout", "20")
    assert "type=pong" in w.stdout, w.stdout + w.stderr


def test_phone_drain_due_slows_while_socket_up():
    from agentic_os.ui.scheduler import phone_drain_due

    assert phone_drain_due(False, 10.0)  # socket down: every 10 s
    assert not phone_drain_due(True, 10.0)  # socket up: skip
    assert not phone_drain_due(True, 30.0)
    assert phone_drain_due(True, 60.0)
