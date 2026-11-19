"""Phone block 3 (voice), plan items 1 to 4, against a local `wrangler dev` relay.

Written from the plan. WebSockets cannot pass through the recording HTTP proxy, so every
test here points both the Mac side and the stand-in phone straight at the relay.
"""
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import httpx
import pytest
import websocket

from agentic_os import phone_link

from .conftest import Env

NUDGE_SECONDS = 2.0


# ---------- helpers ----------
class Mac:
    """One paired Mac+phone, talking straight to the relay. `use()` points phone_link at this Mac."""

    def __init__(self, env, mp, relay_url):
        self.env, self.mp, self.relay_url = env, mp, relay_url

    def use(self):
        for k in ("PHONE_RELAY_URL", "AGENTIC_PHONE_DIR", "PHONE_LOG_PATH"):
            self.mp.setenv(k, self.env.env[k])
        return self

    @property
    def pair_id(self):
        self.use()
        return phone_link.load_pair()["pair_id"]

    def listen_url(self):
        self.use()
        return phone_link._listen_url(phone_link.load_pair())

    def sig(self, label, ts=None, pair_id=None):
        self.use()
        return phone_link._signed(label, pair_id or self.pair_id, "mac", ts or int(time.time()))


def _make_mac(harness, mp, name):
    direct = SimpleNamespace(url=f"http://127.0.0.1:{harness.relay.port}")
    env = Env(harness.tmp, direct, harness.relay.state, name)
    env.pair()
    return Mac(env, mp, direct.url).use()


@pytest.fixture
def mac(harness, monkeypatch):
    return _make_mac(harness, monkeypatch, "a")


def _with(url, **changes):
    """Rewrite query params of a /listen URL; a value of None removes the param."""
    s = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(s.query).items()}
    for k, v in changes.items():
        if v is None:
            q.pop(k, None)
        else:
            q[k] = v
    return urlunsplit((s.scheme, s.netloc, s.path, urlencode(q), ""))


def _refusal(url):
    """Try to open the socket. Return the HTTP status the relay refused with (fail if it opened)."""
    try:
        ws = websocket.create_connection(url, timeout=8)
    except websocket.WebSocketBadStatusException as e:
        return e.status_code
    ws.close()
    pytest.fail("relay opened a /listen socket it should have refused")


def _open(url):
    return websocket.create_connection(url, timeout=8)


def _recv_within(ws, secs):
    ws.settimeout(secs)
    try:
        return ws.recv()
    except websocket.WebSocketTimeoutException:
        return None


def _wait_for(pred, secs, step=0.05):
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()


class Listener:
    def __init__(self, mac):
        mac.use()
        self.nudges, self.states = [], []
        self.stop = threading.Event()
        self.on_nudge = lambda: self.nudges.append(time.monotonic())
        self.errors = []

    def start(self, on_nudge=None):
        def run():
            try:
                phone_link.listen_forever(on_nudge or self.on_nudge, self.states.append, self.stop)
            except BaseException as e:  # the contract: never raises
                self.errors.append(e)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self

    def wait_state(self, s, secs=20):
        return _wait_for(lambda: s in self.states, secs)


@pytest.fixture
def listener(mac):
    li = Listener(mac)
    yield li
    li.stop.set()
    assert not li.errors, li.errors


# ---------- item 1: /listen auth ----------
def test_listen_accepts_a_good_signature(mac):
    ws = _open(mac.listen_url())
    try:
        assert ws.connected
    finally:
        ws.close()


def test_listen_refuses_missing_params(mac):
    good = mac.listen_url()
    for drop in ("sig", "ts", "from", "pair"):
        assert _refusal(_with(good, **{drop: None})) in (400, 401, 403), drop


def test_listen_refuses_bad_signature(mac):
    good = mac.listen_url()
    sig = parse_qs(urlsplit(good).query)["sig"][0]
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    assert _refusal(_with(good, sig=flipped)) == 401
    assert _refusal(_with(good, sig="not-base64!!")) in (400, 401)
    assert _refusal(_with(good, sig="")) in (400, 401)


def test_listen_signature_is_bound_to_timestamp(mac):
    good = mac.listen_url()
    ts = int(parse_qs(urlsplit(good).query)["ts"][0])
    assert _refusal(_with(good, ts=str(ts + 1))) == 401


def test_listen_signature_is_bound_to_the_listen_label(mac):
    ts = int(time.time())
    assert _refusal(_with(mac.listen_url(), ts=str(ts), sig=mac.sig("poll", ts))) == 401
    assert _refusal(_with(mac.listen_url(), ts=str(ts), sig=mac.sig("pair-check", ts))) == 401


def test_listen_requires_from_mac(mac):
    assert _refusal(_with(mac.listen_url(), **{"from": "phone"})) in (400, 401)


@pytest.mark.parametrize("age", [-90, 90, 3600])
def test_listen_refuses_old_or_future_signature(mac, age):
    ts = int(time.time()) - age
    url = _with(mac.listen_url(), ts=str(ts), sig=mac.sig("listen", ts))  # validly signed, wrong time
    assert _refusal(url) in (400, 401)


def test_listen_refuses_another_pairs_signature(harness, monkeypatch):
    a = _make_mac(harness, monkeypatch, "a")
    b = _make_mac(harness, monkeypatch, "b")
    ua, ub = a.listen_url(), b.listen_url()
    assert a.pair_id != b.pair_id
    # A's good signature presented to B's pair, and the reverse
    assert _refusal(_with(ub, sig=parse_qs(urlsplit(ua).query)["sig"][0], ts=parse_qs(urlsplit(ua).query)["ts"][0])) == 401
    assert _refusal(_with(ua, sig=parse_qs(urlsplit(ub).query)["sig"][0], ts=parse_qs(urlsplit(ub).query)["ts"][0])) == 401
    # A signs B's pair id with A's key
    ts = int(time.time())
    assert _refusal(_with(ub, ts=str(ts), sig=a.sig("listen", ts, pair_id=b.pair_id))) == 401
    # both still work with their own
    for u in (ua, ub):
        w = _open(u)
        w.close()


def test_listen_unknown_pair_is_404(mac):
    ghost = "0123456789abcdef" * 2
    ts = int(time.time())
    url = _with(mac.listen_url(), pair=ghost, ts=str(ts), sig=mac.sig("listen", ts, pair_id=ghost))
    assert _refusal(url) == 404


def test_listen_malformed_pair_id_is_400(mac):
    assert _refusal(_with(mac.listen_url(), pair="../../etc")) == 400
    assert _refusal(_with(mac.listen_url(), pair="ABC")) == 400


def test_listen_needs_a_websocket_upgrade(mac):
    r = httpx.get(mac.listen_url().replace("ws://", "http://"), timeout=10)
    assert r.status_code == 426


def test_listen_is_not_open_to_a_pair_that_never_finished(harness, monkeypatch):
    """A pair that started but was never finished by a phone has no Mac key bound: no socket."""
    mac = _make_mac(harness, monkeypatch, "a")
    ghost = "f" * 32
    ts = int(time.time())
    url = _with(mac.listen_url(), pair=ghost, ts=str(ts), sig=mac.sig("listen", ts, pair_id=ghost))
    assert _refusal(url) in (404, 401)


# ---------- item 2 and 3: nudge ----------
def _phone_command(mac, text):
    r = mac.env.phone("command", "--text", text)
    assert r.returncode == 0, r.stdout + r.stderr
    return time.monotonic()


def test_phone_send_nudges_listening_socket_within_2s(mac):
    ws = _open(mac.listen_url())
    got = []
    t = threading.Thread(target=lambda: got.append((_recv_within(ws, 20), time.monotonic())), daemon=True)
    try:
        assert _recv_within(ws, 1.0) is None, "no frame expected before any send"
        ws.settimeout(None)
        t.start()
        t_done = _phone_command(mac, "volume 30")
        t.join(timeout=NUDGE_SECONDS + 3)
        assert got and got[0][0] is not None, "no nudge arrived"
        # arrival is measured against the moment the send returned; the send itself takes the time
        assert got[0][1] - t_done < NUDGE_SECONDS, got[0][1] - t_done
    finally:
        ws.close()


def test_every_send_type_nudges_and_one_nudge_per_message(mac):
    ws = _open(mac.listen_url())
    try:
        for i in range(3):
            if i == 1:
                assert mac.env.phone("ping").returncode == 0
            else:
                _phone_command(mac, f"hello {i}")
            assert _recv_within(ws, NUDGE_SECONDS) is not None, i
        assert _recv_within(ws, 1.0) is None, "extra frame"
    finally:
        ws.close()


def test_new_listener_replaces_old_and_url_is_single_use(mac):
    """One Mac listener per pair (2026-11-19 review fix): a newer socket replaces the older one,
    and a signed /listen URL works once, so a captured URL cannot be replayed."""
    url_a = mac.listen_url()
    a = _open(url_a)
    time.sleep(1.1)  # the next signature needs a later ts
    b = _open(mac.listen_url())
    try:
        _phone_command(mac, "volume 31")
        assert _recv_within(b, NUDGE_SECONDS) is not None, "newest listener must get the nudge"
        try:
            old = _recv_within(a, 1.0)
        except websocket.WebSocketConnectionClosedException:
            old = None  # closed by the relay with code 4000: expected
        assert old in (None, ""), "replaced listener must not get the nudge"  # "" = close frame
    finally:
        a.close()
        b.close()
    with pytest.raises(Exception):
        _open(url_a)  # replayed URL is refused (409)


def test_nudge_holds_no_message_content(mac):
    secret = "SECRET-open-the-vault-8841"
    ws = _open(mac.listen_url())
    try:
        _phone_command(mac, secret)
        frame = _recv_within(ws, NUDGE_SECONDS)
    finally:
        ws.close()
    assert isinstance(frame, str), "nudge should be a text frame"
    assert secret not in frame and "vault" not in frame
    for field in ("ciphertext", "text", "seq", "nonce", "sig", "expires", "pair_id", "from", mac.pair_id):
        assert field not in frame, field
    assert set(json.loads(frame)) == {"t"}
    assert len(frame) < 40


def test_unauthenticated_or_rejected_send_does_not_nudge(mac):
    ws = _open(mac.listen_url())
    try:
        env = {"pair_id": mac.pair_id, "from": "phone", "seq": 1, "expires": int(time.time()) + 600,
               "nonce": "00" * 12, "ciphertext": "AAAA", "sig": "AAAA"}
        r = httpx.post(mac.relay_url + "/send", json=env, timeout=10)
        assert r.status_code >= 400, r.text
        assert _recv_within(ws, 1.5) is None, "a rejected send must not wake the Mac"
    finally:
        ws.close()


def test_idle_socket_stays_open_and_answers_ping(mac):
    ws = _open(mac.listen_url())
    try:
        ws.send("ping")
        assert _recv_within(ws, 5) == "pong"
        assert ws.connected
    finally:
        ws.close()


# ---------- revoke closes sockets ----------
def test_revoke_closes_open_socket_and_blocks_new_ones(mac):
    url = mac.listen_url()
    ws = _open(url)
    try:
        assert phone_link.revoke() is True
        ws.settimeout(5)
        closed = False
        try:
            while True:
                if ws.recv() in ("", None):
                    closed = True
                    break
        except websocket.WebSocketConnectionClosedException:
            closed = True
        except websocket.WebSocketTimeoutException:
            pass
        assert closed, "relay left the socket open after revoke"
    finally:
        ws.close()
    assert _refusal(url) == 404  # same good URL, pair is gone


# ---------- item 4: listen_forever ----------
def test_listen_forever_calls_on_nudge_once_per_nudge(mac, listener):
    listener.start()
    assert listener.wait_state("connected", 15)
    _phone_command(mac, "one")
    assert _wait_for(lambda: len(listener.nudges) >= 1, 5)
    time.sleep(1.5)
    assert len(listener.nudges) == 1, "one nudge must give one call"
    _phone_command(mac, "two")
    assert _wait_for(lambda: len(listener.nudges) >= 2, 5)
    time.sleep(1.5)
    assert len(listener.nudges) == 2
    assert "connected" in listener.states and listener.states.count("connected") == 1


def test_listen_forever_survives_on_nudge_and_on_state_raising(mac):
    li = Listener(mac)
    calls = []

    def bad_nudge():
        calls.append(1)
        raise RuntimeError("boom")

    def bad_state(s):
        raise RuntimeError("state boom")
    li.thread = threading.Thread(
        target=lambda: phone_link.listen_forever(bad_nudge, bad_state, li.stop), daemon=True)
    li.thread.start()
    try:
        time.sleep(2)  # let it connect
        _phone_command(mac, "a")
        assert _wait_for(lambda: len(calls) >= 1, 6)
        _phone_command(mac, "b")
        assert _wait_for(lambda: len(calls) >= 2, 6), "listener died after a raising callback"
        assert li.thread.is_alive()
    finally:
        li.stop.set()


def test_listen_forever_reconnects_after_relay_restart(harness, mac, listener):
    listener.start()
    assert listener.wait_state("connected", 15)
    harness.relay.stop()  # every socket drops; same port and state dir on restart
    assert _wait_for(lambda: any(s.startswith("down") for s in listener.states), 15)
    harness.relay.start()
    assert _wait_for(lambda: listener.states.count("connected") >= 2, 45), listener.states
    before = len(listener.nudges)
    _phone_command(mac, "after restart")
    assert _wait_for(lambda: len(listener.nudges) > before, 6), "no nudge after reconnect"
    assert len(listener.nudges) == before + 1
    assert listener.thread.is_alive() and not listener.errors


def test_listen_forever_revoke_then_repair(mac, listener):
    listener.start()
    assert listener.wait_state("connected", 15)
    assert phone_link.revoke() is True
    assert listener.wait_state("unpaired", 20), listener.states
    mac.env.pair()  # fresh pairing, same dirs
    mac.use()
    assert _wait_for(lambda: listener.states.count("connected") >= 2, 40), listener.states
    before = len(listener.nudges)
    _phone_command(mac, "after repair")
    assert _wait_for(lambda: len(listener.nudges) > before, 6)
    assert listener.thread.is_alive() and not listener.errors


def test_listen_forever_never_raises_when_unpaired(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("PHONE_RELAY_URL", "http://127.0.0.1:9")
    states, errs, stop = [], [], threading.Event()

    def run():
        try:
            phone_link.listen_forever(lambda: None, states.append, stop)
        except BaseException as e:
            errs.append(e)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert _wait_for(lambda: "unpaired" in states, 5)
    assert t.is_alive() and not errs
    stop.set()
    t.join(timeout=15)
    assert not t.is_alive() and not errs


def test_listen_forever_never_raises_when_relay_is_down(mac, listener):
    # point the saved pair at a closed port
    pf = phone_link._pair_file()
    data = json.loads(pf.read_text())
    data["relay"] = "http://127.0.0.1:9"
    pf.write_text(json.dumps(data))
    listener.start()
    assert _wait_for(lambda: any(s.startswith("down") for s in listener.states), 10), listener.states
    time.sleep(2.5)
    assert listener.thread.is_alive() and not listener.errors
    assert len(listener.states) <= 3, listener.states  # state callback fires on change only, not per retry
    listener.stop.set()
    listener.thread.join(timeout=15)
    assert not listener.thread.is_alive()


# ---------- item 6 (static half): only Voice.kt names the Android engines ----------
KT = Path(__file__).resolve().parents[2] / "phone" / "android" / "app" / "src" / "main" / "kotlin" / "kai" / "phone"


def test_only_voice_kt_references_android_speech_engines():
    offenders = [p.name for p in KT.glob("*.kt")
                 if p.name not in ("Voice.kt", "AndroidSpeech.kt") and "AndroidSpeech" in p.read_text()]
    assert offenders == []
    assert "AndroidSpeechInput" in (KT / "Voice.kt").read_text()
    # the interfaces file must stay free of Android imports so a fake engine can live in plain unit tests
    assert "import android" not in (KT / "Speech.kt").read_text()


def test_screen_code_uses_voice_factory_and_interfaces():
    main = (KT / "MainActivity.kt").read_text()
    assert "Voice.input(" in main and "Voice.output(" in main
    assert "SpeechRecognizer" not in main and "TextToSpeech" not in main
