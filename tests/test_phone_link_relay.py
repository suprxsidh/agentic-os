"""Relay connection reuse, fast connect timeout, and connect retry (phone_link)."""
import time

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
