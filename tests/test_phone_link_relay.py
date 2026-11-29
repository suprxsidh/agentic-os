"""Relay connection reuse, fast connect timeout, and connect retry (phone_link)."""
import time

import httpcore
import httpx
import pytest

from agentic_os import phone_link as pl


@pytest.fixture(autouse=True)
def _fresh_client():
    pl._reset_client()
    yield
    pl._reset_client()


def _install(monkeypatch, handler):
    made = []

    def make():
        c = httpx.Client(transport=httpx.MockTransport(handler))
        made.append(c)
        return c

    monkeypatch.setattr(pl, "_make_client", make)
    return made


def test_two_calls_share_one_client(monkeypatch):
    made = _install(monkeypatch, lambda req: httpx.Response(200, json={"ok": True}))
    pl._post("/ack", {}, relay="https://r.example")
    pl._post("/send", {}, relay="https://r.example")
    assert len(made) == 1


def test_poll_uses_the_shared_client(monkeypatch):
    made = _install(monkeypatch, lambda req: httpx.Response(200, json={"messages": []}))
    pl._post("/ack", {}, relay="https://r.example")
    pair = {"relay": "https://r.example", "pair_id": "p" * 32}
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    assert pl._poll(pair, 0, 0) == []
    assert len(made) == 1


def test_timeouts_connect_3s_read_kept(monkeypatch):
    seen = []

    def handler(req):
        seen.append(req.extensions["timeout"])
        return httpx.Response(200, json={})

    _install(monkeypatch, handler)
    pl._post("/send", {}, timeout=15, relay="https://r.example")
    assert seen[0]["connect"] == 3 and seen[0]["read"] == 15


def test_connect_timeout_twice_then_success_is_fast_and_logs(monkeypatch, capsys):
    calls = []

    def handler(req):
        calls.append(1)
        time.sleep(0.05)
        if len(calls) <= 2:
            raise httpx.ConnectTimeout("slow address", request=req)
        return httpx.Response(200, json={"ok": True})

    made = _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "SLOW_TRY_S", 0.01)   # count 50 ms tries as "slow"
    t0 = time.monotonic()
    assert pl._post("/send", {"a": 1}, relay="https://r.example") == {"ok": True}
    assert time.monotonic() - t0 < 8
    assert len(calls) == 3
    assert len(made) == 3          # a fresh client for each retry
    err = capsys.readouterr().err
    slow = [ln for ln in err.splitlines() if "phone relay slow" in ln]
    assert len(slow) == 3          # 2 failed tries + the slow success
    assert "/send" in slow[0] and "try 1" in slow[0] and "ConnectTimeout" in slow[0]
    assert "try 2" in slow[1]


def test_connect_error_gives_up_after_three_tries(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ConnectError("down", request=req)

    _install(monkeypatch, handler)
    with pytest.raises(httpx.ConnectError):
        pl._post("/send", {}, relay="https://r.example")
    assert len(calls) == 3


def test_read_error_resets_client_without_retry(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)

    made = _install(monkeypatch, handler)
    with pytest.raises(httpx.ReadTimeout):
        pl._post("/send", {}, relay="https://r.example")
    assert len(calls) == 1
    assert pl._client is None
    handler_ok = lambda req: httpx.Response(200, json={})
    _install(monkeypatch, handler_ok)
    pl._post("/send", {}, relay="https://r.example")
    assert pl._client is not None and len(made) == 1


def test_pairing_calls_skip_the_pool(monkeypatch):
    made = _install(monkeypatch, lambda req: httpx.Response(200, json={}))
    seen = []

    class R:
        status_code = 200
        def json(self): return {}

    monkeypatch.setattr(pl.httpx, "post", lambda url, **k: (seen.append(url), R())[1])
    pl._post("/pair/start", {}, relay="https://r.example", pooled=False)
    assert seen == ["https://r.example/pair/start"] and made == []


# ---------- keep-alive, short read timeout, counters (2026-11-29) ----------

class _FakeStream(httpcore.NetworkStream):
    def __init__(self):
        self._pending = False

    def read(self, max_bytes, timeout=None):
        if not self._pending:
            return b""
        self._pending = False
        return b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"

    def write(self, buffer, timeout=None):
        self._pending = True

    def close(self):
        pass

    def get_extra_info(self, info):
        return None


class _FakeBackend(httpcore.NetworkBackend):
    def __init__(self):
        self.connects = 0

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connects += 1
        return _FakeStream()


def _pooled_client_with_fake_backend():
    transport = httpx.HTTPTransport(limits=pl._limits())
    backend = _FakeBackend()
    transport._pool._network_backend = backend
    return httpx.Client(transport=transport), backend


def test_keepalive_expiry_is_90s_and_two_connections():
    limits = pl._limits()
    assert limits.keepalive_expiry == 90 and limits.max_keepalive_connections == 2


def test_calls_60s_apart_reuse_one_connection(monkeypatch):
    client, backend = _pooled_client_with_fake_backend()
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    client.get("http://relay.test/poll")
    now[0] += 60
    client.get("http://relay.test/poll")
    assert backend.connects == 1


def test_calls_120s_apart_use_two_connections(monkeypatch):
    client, backend = _pooled_client_with_fake_backend()
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    client.get("http://relay.test/poll")
    now[0] += 120
    client.get("http://relay.test/poll")
    assert backend.connects == 2


def test_dead_pooled_poll_returns_fast_and_retries_on_fresh_client(monkeypatch):
    calls = []

    def handler(req):
        calls.append(req.extensions["timeout"]["read"])
        if len(calls) == 1:
            time.sleep(0.05)
            raise httpx.ReadTimeout("dead socket", request=req)
        return httpx.Response(200, json={"messages": []})

    made = _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    pair = {"relay": "https://r.example", "pair_id": "p" * 32}
    t0 = time.monotonic()
    assert pl._poll(pair, 0, 0) == []
    assert time.monotonic() - t0 < 12
    assert calls == [6, 6]
    assert len(made) == 2          # the retry ran on a fresh client


def test_long_poll_keeps_35s_read_timeout_and_no_read_retry(monkeypatch):
    seen = []

    def handler(req):
        seen.append(req.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow", request=req)

    _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    pair = {"relay": "https://r.example", "pair_id": "p" * 32}
    with pytest.raises(httpx.ReadTimeout):
        pl._poll(pair, 0, 25)
    assert seen == [35]


def test_ack_uses_short_timeout(monkeypatch):
    seen = []

    def handler(req):
        seen.append(req.extensions["timeout"]["read"])
        return httpx.Response(200, json={})

    _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    pl._ack({"relay": "https://r.example", "pair_id": "p" * 32}, 3)
    assert seen == [6]


def test_send_read_retry_treats_409_as_delivered(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(409, json={"error": "seq not above last"})

    _install(monkeypatch, handler)
    assert pl._post("/send", {}, timeout=6, relay="https://r.example") == {"ok": True}
    assert len(calls) == 2


def test_counters_count_calls_and_fresh_clients(monkeypatch):
    _install(monkeypatch, lambda req: httpx.Response(200, json={}))
    c0, f0 = pl._calls, pl._fresh_clients
    pl._post("/ack", {}, relay="https://r.example")
    pl._post("/ack", {}, relay="https://r.example")
    pl._post("/ack", {}, relay="https://r.example")
    assert pl._calls - c0 == 3
    assert pl._fresh_clients - f0 == 1
    pl._reset_client()
    pl._post("/ack", {}, relay="https://r.example")
    assert pl._fresh_clients - f0 == 2


def test_slow_log_line_has_counters(monkeypatch, capsys):
    def handler(req):
        time.sleep(0.03)
        return httpx.Response(200, json={})

    _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "SLOW_TRY_S", 0.01)
    pl._post("/send", {}, relay="https://r.example")
    line = [ln for ln in capsys.readouterr().err.splitlines() if "phone relay slow" in ln][0]
    assert "fresh_clients " in line and "calls " in line
