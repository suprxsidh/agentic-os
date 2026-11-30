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


def test_read_error_retries_once_then_resets_client(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)

    made = _install(monkeypatch, handler)
    with pytest.raises(httpx.ReadTimeout):
        pl._post("/send", {}, relay="https://r.example")
    assert len(calls) == 1 + pl.READ_RETRIES
    assert pl._client is None
    handler_ok = lambda req: httpx.Response(200, json={})
    made_ok = _install(monkeypatch, handler_ok)
    pl._post("/send", {}, relay="https://r.example")
    assert pl._client is not None and len(made_ok) == 1
    assert len(made) == 2   # first try + one fresh client for the read retry


def test_pairing_calls_use_the_shared_client(monkeypatch):
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(200, json={})

    made = _install(monkeypatch, handler)
    pl._post("/pair/start", {}, relay="https://r.example", pooled=False)
    assert seen == ["https://r.example/pair/start"] and len(made) == 1


def test_pair_begin_retries_a_failed_connect(monkeypatch, tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("down", request=req)
        return httpx.Response(200, json={})

    made = _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "public_keys", lambda: ("sp", "bp"))
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    saved = []
    monkeypatch.setattr(pl, "_save_pair", lambda p: saved.append(p))
    out = pl.pair_begin("https://r.example")
    assert len(calls) == 2 and len(made) == 2
    assert out["relay"] == "https://r.example" and saved


# ---------- reset reasons, split counters, long-poll retry (2026-11-30) ----------

def test_reset_reasons_are_logged_and_counted(monkeypatch, capsys):
    pl._reset_reasons.clear()
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=req)
        if len(calls) == 2:
            raise httpx.ConnectError("down", request=req)
        return httpx.Response(200, json={"ok": True})

    _install(monkeypatch, handler)
    assert pl._post("/ack", {}, relay="https://r.example") == {"ok": True}
    err = capsys.readouterr().err
    assert "phone relay reset: ReadTimeout path=/ack" in err
    assert "phone relay reset: ConnectError path=/ack" in err
    assert pl._reset_reasons == {"ReadTimeout": 1, "ConnectError": 1}
    monkeypatch.setattr(pl, "SLOW_TRY_S", -1)
    pl._slow_log("/ack", 5, 1, "x")
    assert "'ReadTimeout': 1" in capsys.readouterr().err


def test_read_timeout_then_two_connect_errors_then_success(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=req)
        if len(calls) in (2, 3):
            raise httpx.ConnectError("down", request=req)
        return httpx.Response(200, json={"ok": True})

    _install(monkeypatch, handler)
    assert pl._post("/ack", {}, relay="https://r.example") == {"ok": True}
    assert len(calls) == 4


def test_long_poll_retries_once_on_a_fresh_client(monkeypatch):
    calls = []
    reads = []

    def handler(req):
        calls.append(1)
        reads.append(req.extensions["timeout"]["read"])
        if len(calls) == 1:
            raise httpx.ReadTimeout("hung", request=req)
        return httpx.Response(200, json={"messages": []})

    made = _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    pair = {"relay": "https://r.example", "pair_id": "p" * 32}
    assert pl._poll(pair, 0, 25) == []
    assert len(calls) == 2 and len(made) == 2
    assert reads == [pl.POLL_URL_TIMEOUT_S, pl.POLL_URL_TIMEOUT_S]


def test_long_poll_does_not_try_a_third_time(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ReadTimeout("hung", request=req)

    _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    pair = {"relay": "https://r.example", "pair_id": "p" * 32}
    with pytest.raises(httpx.ReadTimeout):
        pl._poll(pair, 0, 25)
    assert len(calls) == 2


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


def test_long_poll_keeps_35s_read_timeout_on_first_try(monkeypatch):
    seen = []

    def handler(req):
        seen.append(req.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow", request=req)

    _install(monkeypatch, handler)
    monkeypatch.setattr(pl, "_signed", lambda *a: "sig")
    pair = {"relay": "https://r.example", "pair_id": "p" * 32}
    with pytest.raises(httpx.ReadTimeout):
        pl._poll(pair, 0, 25)
    assert seen == [35, 35]   # one retry on a fresh client (block 3)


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


# ---------- block 1: prefer the last good server address ----------

def _local_relay():
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            b = b'{"ok": true}'
            self.send_response(200)
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass

    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    except PermissionError:
        import pytest
        pytest.skip("sandbox does not allow binding a local socket")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_dead_address_first_is_skipped_once_good_one_is_known(monkeypatch, capsys):
    import socket
    real = socket.create_connection
    tried = []

    def fake(address, timeout=None, source_address=None, **kw):
        host, port = address
        if host == "relay.test":      # DNS order: dead address first, as Python would try it
            for ip in ("203.0.113.9", "127.0.0.1"):
                try:
                    return fake((ip, port), timeout, source_address)
                except OSError:
                    continue
            raise OSError("no address")
        tried.append(host)
        if host == "203.0.113.9":
            time.sleep(0.4)
            raise socket.timeout("timed out")
        return real((host, port), timeout, source_address)

    monkeypatch.setattr(socket, "create_connection", fake)
    pl._preferred_addr.clear()
    srv = _local_relay()
    url = f"http://relay.test:{srv.server_address[1]}"
    try:
        t0 = time.monotonic()
        assert pl._post("/ack", {}, relay=url) == {"ok": True}
        first = time.monotonic() - t0
        assert pl._preferred_addr.get("relay.test") == "127.0.0.1"
        assert "phone relay address: relay.test None -> 127.0.0.1" in capsys.readouterr().err
        pl._reset_client()                       # a brand-new connection
        tried.clear()
        t0 = time.monotonic()
        assert pl._post("/ack", {}, relay=url) == {"ok": True}
        assert time.monotonic() - t0 < 0.3
        assert "203.0.113.9" not in tried
        assert first >= 0.4                      # the first call after a restart pays for the dead address
    finally:
        srv.shutdown()
        pl._preferred_addr.clear()


def test_no_address_learned_without_a_network_stream(monkeypatch):
    pl._preferred_addr.clear()
    _install(monkeypatch, lambda req: httpx.Response(200, json={}))   # mock transport: no network_stream
    pl._post("/ack", {}, relay="https://r.example")
    assert pl._preferred_addr == {}


# ---------- block 2: thread safety ----------

def _fake_pair(monkeypatch):
    state = {"send_seq": 0, "relay": "https://r.example"}
    rows = []
    monkeypatch.setattr(pl, "_paired", lambda: dict(state))
    monkeypatch.setattr(pl, "_save_pair", lambda p: state.update(p))
    monkeypatch.setattr(pl, "seal", lambda pair, msg, seq, ttl: {"seq": seq})
    monkeypatch.setattr(pl, "log_event", lambda kind, **f: rows.append((kind, f)))
    return rows


def test_409_counted_as_delivered_logs_the_seq(monkeypatch):
    rows = _fake_pair(monkeypatch)
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(409, json={"error": "seq not above last"})

    _install(monkeypatch, handler)
    pl._post("/send", {"seq": 7}, timeout=6, relay="https://r.example")
    assert ("send_duplicate_ok", {"seq": 7}) in rows


def test_concurrent_sends_during_resets_lose_no_seq(monkeypatch):
    import json
    import threading
    rows = _fake_pair(monkeypatch)
    seen, errors = [], []

    def handler(req):
        seen.append(json.loads(req.content)["seq"])
        return httpx.Response(200, json={"ok": True})

    _install(monkeypatch, handler)
    stop = threading.Event()

    def sender():
        try:
            for _ in range(25):
                pl.send({"type": "reply"})
        except Exception as e:      # noqa: BLE001
            errors.append(e)

    def resetter():
        while not stop.is_set():
            pl._reset_client()
            time.sleep(0.001)

    r = threading.Thread(target=resetter)
    r.start()
    ts = [threading.Thread(target=sender) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    stop.set()
    r.join()
    assert errors == []
    assert seen == list(range(1, 51))           # none lost, none out of order
    assert [f["seq"] for k, f in rows if k == "sent"] == list(range(1, 51))


def test_failed_send_logs_its_seq(monkeypatch):
    rows = _fake_pair(monkeypatch)

    def handler(req):
        raise httpx.ConnectError("down", request=req)

    _install(monkeypatch, handler)
    with pytest.raises(httpx.ConnectError):
        pl.send({"type": "reply"})
    assert any(k == "send_failed" and f["seq"] == 1 for k, f in rows)


def test_closed_client_runtimeerror_retries_on_new_client(monkeypatch):
    class Dead:
        def request(self, *a, **k):
            raise RuntimeError("Cannot send a request, as the client has been closed.")

        def close(self):
            pass

    good = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True})))
    clients = [Dead(), good]
    monkeypatch.setattr(pl, "_make_client", lambda: clients.pop(0))
    assert pl._post("/ack", {}, relay="https://r.example") == {"ok": True}


def test_tick_survives_runtimeerror(monkeypatch):
    monkeypatch.setattr(pl, "load_pair", lambda: {"state": "paired"})

    def boom(**kw):
        raise RuntimeError("client closed")

    monkeypatch.setattr(pl, "drain", boom)
    assert "RuntimeError" in pl.tick()["error"]
