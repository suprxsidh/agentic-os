"""Mac side of the Kai phone link (block 1a).

Keys: Ed25519 (signing) and X25519 (sealed box) via PyNaCl. They live in
~/.config/agentic-os/phone/ (mode 0600), never in ~/brain. The relay sees
sealed bytes only. Message text is data: nothing here runs a shell.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from urllib.parse import urlencode

import httpx
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.signing import SigningKey, VerifyKey
from nacl.exceptions import BadSignatureError, CryptoError

from .config import brain_root, state_dir
from .logrotate import rotate_if_big

DEFAULT_TTL_S = 7 * 24 * 3600
COMMAND_TIMEOUT_S = 90
MAX_COMMAND_CHARS = 500
POLL_URL_TIMEOUT_S = 35


class PhoneError(Exception):
    pass


# ---------- paths and files ----------

def phone_dir() -> Path:
    env = os.environ.get("AGENTIC_PHONE_DIR")
    d = Path(env).expanduser() if env else state_dir() / "phone"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def log_path() -> Path:
    env = os.environ.get("PHONE_LOG_PATH")
    return Path(env).expanduser() if env else brain_root() / "kai" / "phone_log.jsonl"


def relay_url() -> str:
    url = os.environ.get("PHONE_RELAY_URL", "").rstrip("/")
    if not url:
        raise PhoneError("PHONE_RELAY_URL is not set")
    return url


def _write_private(path: Path, data: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def log_event(kind: str, **fields) -> None:
    """Append one row to the phone log (mode 0600)."""
    p = log_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    rotate_if_big(p)
    row = {"ts": int(time.time()), "kind": kind, **fields}
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode())
    finally:
        os.close(fd)
    os.chmod(p, 0o600)


# ---------- keys ----------

def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


def load_keys() -> tuple[SigningKey, PrivateKey]:
    """Load the Mac keys, creating them on first use."""
    p = phone_dir() / "keys.json"
    if not p.exists():
        data = {"sign": _b64(bytes(SigningKey.generate())), "box": _b64(bytes(PrivateKey.generate()))}
        _write_private(p, json.dumps(data))
    data = json.loads(p.read_text())
    return SigningKey(_unb64(data["sign"])), PrivateKey(_unb64(data["box"]))


def public_keys() -> tuple[str, str]:
    sk, bk = load_keys()
    return _b64(bytes(sk.verify_key)), _b64(bytes(bk.public_key))


def fingerprint(sign_pk: str, box_pk: str) -> str:
    h = hashlib.sha256(_unb64(sign_pk) + _unb64(box_pk)).hexdigest()[:20]
    return "-".join(h[i:i + 4] for i in range(0, 20, 4))


# ---------- pair state ----------

def _pair_file() -> Path:
    return phone_dir() / "pair.json"


def load_pair() -> dict | None:
    p = _pair_file()
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _save_pair(pair: dict) -> None:
    _write_private(_pair_file(), json.dumps(pair))


def _paired() -> dict:
    pair = load_pair()
    if not pair or pair.get("state") != "paired":
        raise PhoneError("not paired; run `agentic phone pair`")
    return pair


# ---------- envelope ----------

def _canon(env: dict) -> bytes:
    return "|".join(str(env[k]) for k in ("pair_id", "from", "seq", "expires", "nonce", "ciphertext")).encode()


def seal(pair: dict, message: dict, seq: int, ttl: int = DEFAULT_TTL_S) -> dict:
    """Seal a message to the phone and sign the envelope."""
    sk, _ = load_keys()
    box = SealedBox(PublicKey(_unb64(pair["phone_box"])))
    env = {
        "pair_id": pair["pair_id"], "from": "mac", "seq": seq,
        "expires": int(time.time()) + ttl,
        "nonce": secrets.token_hex(12),
        "ciphertext": _b64(box.encrypt(json.dumps(message).encode())),
    }
    env["sig"] = _b64(sk.sign(_canon(env)).signature)
    return env


def verify_envelope(pair: dict, env: dict) -> bool:
    try:
        if env.get("from") != "phone" or env.get("pair_id") != pair["pair_id"]:
            return False
        VerifyKey(_unb64(pair["phone_sign"])).verify(_canon(env), _unb64(env["sig"]))
        return True
    except (BadSignatureError, KeyError, ValueError, TypeError):
        return False


def open_envelope(pair: dict, env: dict) -> dict:
    """Verify the signature, then decrypt. Raises PhoneError on any failure."""
    if not verify_envelope(pair, env):
        raise PhoneError("bad signature")
    _, bk = load_keys()
    try:
        plain = SealedBox(bk).decrypt(_unb64(env["ciphertext"]))
        msg = json.loads(plain)
    except (CryptoError, ValueError) as e:
        raise PhoneError("cannot decrypt") from e
    if not isinstance(msg, dict):
        raise PhoneError("bad payload")
    return msg


# ---------- relay calls ----------

CONNECT_TIMEOUT_S = 3
CONNECT_TRIES = 3          # first try plus 2 retries
SLOW_TRY_S = 2.0
KEEPALIVE_EXPIRY_S = 90    # Cloudflare closes idle connections after about 100 s
SHORT_READ_TIMEOUT_S = 6   # polls with wait=0, /send, /ack: a dead pooled socket fails fast
_client: httpx.Client | None = None
_client_lock = threading.Lock()
_send_lock = threading.Lock()
_fresh_clients = 0         # new clients built since agentd start
_calls = 0                 # relay calls since agentd start
_reset_reasons: dict[str, int] = {}   # client resets by exception class since agentd start
READ_RETRIES = 1
WS_CONNECT_TIMEOUT_S = 5


def _limits() -> httpx.Limits:
    return httpx.Limits(max_keepalive_connections=2, keepalive_expiry=KEEPALIVE_EXPIRY_S)


_preferred_addr: dict[str, str] = {}   # relay host -> last server address that answered


def _prefer_backend(inner):
    """Wrap an httpcore network backend: for a relay host with a known good address, try that
    address first. Any other host, or no known address, uses the normal DNS order."""
    class _Prefer(type(inner)):
        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            ip = _preferred_addr.get(host)
            if ip:
                try:
                    return super().connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                               socket_options=socket_options)
                except Exception:
                    _preferred_addr.pop(host, None)   # stale: fall back to DNS order
            return super().connect_tcp(host, port, timeout=timeout, local_address=local_address,
                                       socket_options=socket_options)
    try:
        wrapped = _Prefer.__new__(_Prefer)
        wrapped.__dict__.update(inner.__dict__)
        return wrapped
    except Exception:
        return inner


def _make_client() -> httpx.Client:
    transport = httpx.HTTPTransport(limits=_limits())
    try:
        pool = transport._pool
        pool._network_backend = _prefer_backend(pool._network_backend)
    except Exception:
        pass   # httpcore internals changed: keep the plain DNS order
    return httpx.Client(transport=transport)


def _learn_addr(url: str, r: httpx.Response) -> None:
    """Remember which server address answered, for the relay host only."""
    try:
        host = httpx.URL(url).host
        stream = r.extensions.get("network_stream")
        info = stream.get_extra_info("server_addr") if stream is not None else None
        ip = info[0] if info else None
    except Exception:
        return
    if not ip or not host:
        return
    old = _preferred_addr.get(host)
    if old != ip:
        _preferred_addr[host] = ip
        print(f"phone relay address: {host} {old} -> {ip}", file=sys.stderr, flush=True)


def _get_client() -> httpx.Client:
    global _client, _fresh_clients
    with _client_lock:
        if _client is None:
            _client = _make_client()
            _fresh_clients += 1
        return _client


def _bump_calls() -> None:
    global _calls
    with _client_lock:
        _calls += 1


def _note_reset(reason: str, path: str) -> None:
    """Count and log one client reset: the exception class and the call path."""
    with _client_lock:
        _reset_reasons[reason] = _reset_reasons.get(reason, 0) + 1
    print(f"phone relay reset: {reason} path={path}", file=sys.stderr, flush=True)


def _reset_client(failed: httpx.Client | None = None) -> None:
    """Drop the shared client. With `failed`, drop it only if it is still the current one:
    another thread may already have swapped in a new client that must not be closed."""
    global _client
    with _client_lock:
        if failed is not None and _client is not failed:
            return
        old, _client = _client, None
    if old is not None:
        try:
            old.close()
        except Exception:
            pass


def _slow_log(path: str, ms: int, attempt: int, result: str) -> None:
    print(f"phone relay slow: {path} {ms} ms try {attempt} {result} "
          f"fresh_clients {_fresh_clients} calls {_calls} resets {dict(_reset_reasons)}",
          file=sys.stderr, flush=True)


_READ_RETRY_ERRORS = (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError)


def _relay_request(method: str, url: str, path: str, read_timeout: float, **kw) -> httpx.Response:
    """One relay call on the shared client. Connect timeout 3 s. A connect error or connect
    timeout retries on a fresh client, up to CONNECT_TRIES tries. A read error on a short
    or long call retries READ_RETRIES time on a fresh client. Connect and read retries use
    separate counters. Any other transport error resets the client and is raised. Each try
    over 2 s is logged."""
    _bump_calls()
    timeout = httpx.Timeout(read_timeout, connect=CONNECT_TIMEOUT_S)
    connect_tries = 1
    read_retries = 0
    retried_closed = False
    attempt = 0
    while True:
        attempt += 1
        t0 = time.monotonic()
        client = _get_client()
        try:
            r = client.request(method, url, timeout=timeout, **kw)
        except RuntimeError:
            # Another thread reset (closed) this client between our get and our request.
            if retried_closed:
                raise
            retried_closed = True
            _reset_client(client)   # no-op when another thread already swapped it
            continue
        except httpx.TransportError as e:
            ms = int((time.monotonic() - t0) * 1000)
            if ms > SLOW_TRY_S * 1000:
                _slow_log(path, ms, attempt, type(e).__name__)
            _note_reset(type(e).__name__, path)
            _reset_client(client)
            if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) and connect_tries < CONNECT_TRIES:
                connect_tries += 1
                continue
            if isinstance(e, _READ_RETRY_ERRORS) and read_retries < READ_RETRIES:
                read_retries += 1
                continue
            raise
        ms = int((time.monotonic() - t0) * 1000)
        if ms > SLOW_TRY_S * 1000:
            _slow_log(path, ms, attempt, f"ok {r.status_code}")
        if read_retries and path == "/send" and r.status_code == 409:
            # The first try reached the relay before it timed out: the message is stored.
            body = kw.get("json")
            log_event("send_duplicate_ok", seq=body.get("seq") if isinstance(body, dict) else None)
            return httpx.Response(200, json={"ok": True})
        _learn_addr(url, r)
        return r
    raise AssertionError("unreachable")


def _post(path: str, body: dict, timeout: float = 15, relay: str | None = None,
          pooled: bool = True) -> dict:
    """POST to the relay on the shared client, with retries. Paired calls pass the pair's own
    relay, so a stale env never wins. `pooled` is kept for old callers and is ignored."""
    url = (relay or relay_url()).rstrip("/") + path
    r = _relay_request("POST", url, path, timeout, json=body)
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code != 200:
        raise PhoneError(f"relay {path} refused: {r.status_code} {data.get('error', '')}".strip())
    return data


def _signed(label: str, *parts) -> str:
    sk, _ = load_keys()
    return _b64(sk.sign("|".join([label, *map(str, parts)]).encode()).signature)


# ---------- pairing ----------

def pair_begin(url: str | None = None) -> dict:
    """Register a pending pair. Returns the QR payload (includes the one-time token)."""
    relay = (url or relay_url()).rstrip("/")
    os.environ.setdefault("PHONE_RELAY_URL", relay)
    sign_pk, box_pk = public_keys()
    pair_id = secrets.token_hex(16)
    token = secrets.token_urlsafe(24)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    sig = _signed("pair-start", pair_id, sign_pk, box_pk, token_hash)
    _post("/pair/start", {"pair_id": pair_id, "op": "create", "mac_sign": sign_pk, "mac_box": box_pk,
                          "token_hash": token_hash, "sig": sig}, relay=relay)
    _save_pair({"relay": relay, "pair_id": pair_id, "state": "pending",
                "send_seq": 0, "last_seen_seq": 0})
    return {"relay": relay, "pair_id": pair_id, "token": token, "sign": sign_pk, "box": box_pk}


def pair_wait(timeout: float = 120, interval: float = 2) -> tuple[str, str] | None:
    """Wait for the phone to finish pairing. Returns its public keys, or None on timeout."""
    pair = load_pair()
    if not pair or pair.get("state") != "pending":
        raise PhoneError("no pending pair")
    deadline = time.time() + timeout
    while time.time() < deadline:
        ts = int(time.time())
        data = _post("/pair/start", {"pair_id": pair["pair_id"], "op": "check", "ts": ts,
                                      "sig": _signed("pair-check", pair["pair_id"], ts)},
                     relay=pair.get("relay"))
        if data.get("state") == "paired" and data.get("phone_sign"):
            return data["phone_sign"], data["phone_box"]
        time.sleep(interval)
    return None


def pair_confirm(phone_sign: str, phone_box: str) -> None:
    pair = load_pair()
    if not pair or pair.get("state") != "pending":
        raise PhoneError("no pending pair")
    pair.update(state="paired", phone_sign=phone_sign, phone_box=phone_box)
    _save_pair(pair)
    log_event("paired", pair_id=pair["pair_id"], phone_fp=fingerprint(phone_sign, phone_box))


# ---------- send, drain, revoke ----------

def _wa_pending() -> bool:
    """True while Kai holds a WhatsApp question or saved message: words he says now may be the message."""
    try:
        from . import hands_store
        return hands_store.peek_pending_meta().get("waiting_tool") in ("whatsapp_send", "confirm")
    except Exception:
        return False


def _loggable(message: dict, private: bool = False) -> dict:
    """Copy of a message for the log: pane text cut to 200 chars per line, secret text hidden.

    private: a WhatsApp turn. Message text, recipient name and the spoken question never reach the log."""
    out = dict(message)
    if "ntfy_topic" in out:  # a secret: it lets anyone post alerts to the phone
        out["ntfy_topic"] = "[hidden]"
    if isinstance(out.get("confirm"), dict):  # the card holds the name and the exact text
        c = out["confirm"]
        out["confirm"] = {"kind": c.get("kind"), "id": c.get("id"), "to": "[hidden]", "text": "[hidden]"}
        private = True
    if out.get("type") == "command":  # words he said can hold a name or a message: log only size and a short hash
        t = out.get("text")
        if isinstance(t, str):
            out["text"] = f"[{len(t)} chars #{hashlib.sha256(t.encode()).hexdigest()[:8]}]"
        if "alts" in out:
            out["alts"] = "[hidden]"
        return out
    if out.get("type") in ("call_turn", "call_reply"):  # a call holds his answers and Kai's questions: no words in the log
        for k in ("text", "say"):
            if isinstance(out.get(k), str):
                out[k] = f"[{len(out[k])} chars]"
        return out
    if private and out.get("type") in ("reply", "command"):
        for k in ("text", "say", "spoken", "alts"):
            if k in out:
                out[k] = "[hidden]"
        return out
    cut = lambda x: x[:200] if isinstance(x, str) else x
    if isinstance(out.get("lines"), list):
        out["lines"] = [cut(x) for x in out["lines"]]
    if isinstance(out.get("sessions"), list):
        out["sessions"] = [{**r, "last": cut(r.get("last")), "title": cut(r.get("title"))}
                           if isinstance(r, dict) else r for r in out["sessions"]]
    if out.get("type") == "say" and isinstance(out.get("text"), str):
        from . import claude_sessions as cs
        out["text"] = "[redacted]" if cs._SECRET.search(out["text"]) else cut(out["text"])
    return out


def send(message: dict, ttl: int = DEFAULT_TTL_S, private: bool = False) -> int:
    # One send at a time: seq increment, post and log stay in order, so a later seq
    # never reaches the relay ahead of an earlier one that is still posting.
    with _send_lock:
        pair = _paired()
        pair["send_seq"] = int(pair.get("send_seq", 0)) + 1
        seq = pair["send_seq"]
        _save_pair(pair)   # save first: a burnt seq is harmless, a reused one is refused
        env = seal(pair, message, seq, ttl)
        try:
            _post("/send", env, timeout=SHORT_READ_TIMEOUT_S, relay=pair.get("relay"))
        except Exception as e:
            log_event("send_failed", seq=seq, type=message.get("type"), error=type(e).__name__)
            raise
        log_event("sent", seq=seq, type=message.get("type"),
                  message=_loggable(message, private=message.get("type") == "reply" and (private or _wa_pending())))
        return seq


def _poll(pair: dict, after: int, wait: int) -> list[dict]:
    ts = int(time.time())
    sig = _signed("poll", pair["pair_id"], "mac", after, ts)
    read_timeout = POLL_URL_TIMEOUT_S if wait > 0 else SHORT_READ_TIMEOUT_S
    r = _relay_request("GET", pair["relay"] + "/poll", "/poll", read_timeout, params={
        "pair": pair["pair_id"], "from": "mac", "after": after, "ts": ts, "wait": wait, "sig": sig})
    if r.status_code != 200:
        raise PhoneError(f"relay /poll refused: {r.status_code}")
    return r.json().get("messages", [])


def _ack(pair: dict, upto: int) -> None:
    ts = int(time.time())
    _post("/ack", {"pair_id": pair["pair_id"], "from": "mac", "upto": upto, "ts": ts,
                   "sig": _signed("ack", pair["pair_id"], "mac", upto, ts)},
          timeout=SHORT_READ_TIMEOUT_S, relay=pair.get("relay"))


class DrainBusy(PhoneError):
    """Another drain holds the lock."""


def drain(wait: int = 0, block: bool = True, runner=None, tapper=None) -> dict:
    """Fetch queued phone messages, check them, answer pings, ack the relay.

    One drain at a time (agentd and the CLI share a file lock), so a message
    is never answered twice. block=False raises DrainBusy instead of waiting."""
    fd = os.open(phone_dir() / "drain.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB))
        except BlockingIOError as e:
            raise DrainBusy("another drain is running") from e
        return _drain_locked(wait, runner, tapper)
    finally:
        os.close(fd)  # closing releases the lock


def pong_message(ack: int) -> dict:
    """The answer to a ping. idle_s (seconds since the last key or mouse input) lets the phone
    show "Mac: awake" or "idle 12 min". Left out when the idle time is unknown.
    listen_only: true is added only while listen-only mode is on."""
    msg = {"type": "pong", "ack": ack, "ts": int(time.time())}
    try:
        from .ntfy import idle_seconds
        idle = idle_seconds()
    except Exception:
        idle = None
    if idle is not None:
        msg["idle_s"] = int(idle)
    try:  # voice test mode: the phone records clips only while this is true. Left out when off.
        from . import hands
        if hands.listen_only_on():
            msg["listen_only"] = True
    except Exception:
        pass
    return msg


def config_message(ack: int) -> dict:
    """The answer to a phone "config" request: the ntfy alert topic, over the sealed channel.
    The topic is a secret: it is left out when unset, and _loggable hides it from the log."""
    from .ntfy import topic
    msg = {"type": "config_reply", "ack": ack, "ts": int(time.time())}
    t = topic()
    if t:
        msg["ntfy_topic"] = t
    return msg


PROGRESS_TTL_S = 300


def progress_message(now: float | None = None) -> dict:
    """The running line for the phone: {"type": "progress", "running": bool, ...}. Fields come from the
    shared stage file (stage, step, steps, mins, left). `running` False means no job runs."""
    from . import builds, progress
    now = time.time() if now is None else now
    try:
        keys = builds.live_stage_keys(brain_root())
    except OSError:
        keys = set()
    summary = progress.running_summary(builds.status_root(), now, live=lambda k: k in keys)
    if summary is None:
        return {"type": "progress", "running": False, "ts": int(now)}
    return {"type": "progress", "running": True, "ts": int(now), **summary}


def send_progress(force: bool = False) -> bool:
    """Send the running line when it changed (it changes about once a minute). `force` sends it even if
    unchanged (the app just started). An idle Mac that never sent a line stays silent. Never raises."""
    try:
        msg = progress_message()
        sig = json.dumps({k: v for k, v in msg.items() if k != "ts"}, sort_keys=True)
        marker = phone_dir() / "progress_last.json"
        last = marker.read_text() if marker.exists() else None
        if not force and (last == sig or (last is None and not msg["running"])):
            return False
        send(msg, ttl=PROGRESS_TTL_S)
        _write_private(marker, sig)
        return True
    except Exception as e:  # a courtesy line; never break a drain
        log_event("progress_error", error=type(e).__name__)
        return False


def tick() -> dict | None:
    """agentd's drain. None when unpaired or another drain is running.
    Network and relay failures come back as {"error": ...}; nothing raises."""
    pair = load_pair()
    if not pair or pair.get("state") != "paired":
        retry_pending_revoke()
        return None
    try:
        out = drain(wait=0, block=False)
        send_progress()
        return out
    except DrainBusy:
        return None
    except (PhoneError, httpx.HTTPError, OSError, ValueError, RuntimeError) as e:
        return {"error": f"{type(e).__name__}: {e}"[:200]}


SAY_PREFIX = "PHONE_SAY: "
CARD_PREFIX = "PHONE_CONFIRM: "  # hands prints the WhatsApp card as one JSON line before PHONE_SAY
SPOKEN_PREFIX = "PHONE_SPOKEN: "  # what the phone says aloud; empty means tone only (Part 6)
PRIVATE_PREFIX = "PHONE_PRIVATE: "  # hands prints this when the run touched a WhatsApp name or text
QUIET_PREFIX = "PHONE_QUIET: "  # hands prints this just before PHONE_SAY when the phone should only play a tone


def _listen_url(pair: dict) -> str:
    ts = int(time.time())
    sig = _signed("listen", pair["pair_id"], "mac", ts)
    base = pair["relay"].rstrip("/")
    ws = "wss://" + base[8:] if base.startswith("https://") else "ws://" + base.removeprefix("http://")
    return f"{ws}/listen?" + urlencode({"pair": pair["pair_id"], "from": "mac", "ts": ts, "sig": sig})


def listen_forever(on_nudge, on_state=None, stop: threading.Event | None = None) -> None:
    """Hold a WebSocket to the relay; call on_nudge() for each {"t":"new"}. Never raises.

    Reconnects with backoff (1 s up to 60 s) and re-signs each connect.
    on_state(str) is called only when the state changes: "connected", "down: <why>", "unpaired"."""
    import websocket  # websocket-client

    # websocket-client cannot set a connect timeout apart from the socket timeout. Its default
    # (used for the connect, and for socket calls after select says data is ready) is 5 s.
    # Reads wait in select with ping_interval/ping_timeout, so they are not cut by this.
    websocket.setdefaulttimeout(WS_CONNECT_TIMEOUT_S)
    stop = stop or threading.Event()
    last = [None]

    def state(s: str) -> None:
        if s != last[0]:
            last[0] = s
            if on_state:
                try:
                    on_state(s)
                except Exception:
                    pass

    delay = 1.0
    while not stop.is_set():
        started = time.monotonic()
        try:
            pair = load_pair()
            if not pair or pair.get("state") != "paired":
                state("unpaired")
                stop.wait(10)
                continue

            def on_open(ws):
                state("connected")

            def on_message(ws, msg):
                try:
                    if json.loads(msg).get("t") == "new":
                        on_nudge()
                except Exception:
                    pass

            app = websocket.WebSocketApp(_listen_url(pair), on_open=on_open, on_message=on_message)
            app.run_forever(ping_interval=30, ping_timeout=10)
            state("down: closed")
        except Exception as e:  # never fatal
            state(f"down: {type(e).__name__}")
        if time.monotonic() - started > 30:
            delay = 1.0  # it was healthy for a while
        stop.wait(delay)
        delay = min(delay * 2, 60.0)


_CURRENT = threading.local()  # seq of the phone command being run: its id for the hands run-once check


def run_command(text: str) -> tuple[bool, str]:
    """Two-value form of run_command_full (kept for older callers)."""
    ok, line, _ = run_command_full(text)
    return ok, line


def run_command_full(text: str, alts: list[str] | None = None) -> tuple[bool, str, str]:
    """Three-value form of run_command_quiet: (ok, reply line, say)."""
    return run_command_quiet(text, alts)[:3]


def run_command_quiet(text: str, alts: list[str] | None = None, tap: str | None = None) -> tuple[bool, str, str, bool, dict | None]:
    """Five-value form of run_command_spoken."""
    return run_command_spoken(text, alts, tap)[:5]


def run_command_spoken(text: str, alts: list[str] | None = None, tap: str | None = None) -> tuple[bool, str, str, bool, dict | None, str | None]:
    """Run one phone command through Kai hands, as a child process.
    Returns (ok, reply line, say, quiet, card, spoken). card is the WhatsApp confirm card, else None.
    spoken is the phrase for the phone to say aloud ("" = tone only); None when hands printed none.

    HANDS_SOURCE=phone makes hands refuse tier 2 tools in code and skip Mac banners.
    tap is "<card id>:<yes|no>" from a signed confirm message: hands then skips the model and answers the card."""
    exe = Path(sys.executable).with_name("agentic")
    argv = [str(exe) if exe.exists() else "agentic", "hands", "--", text]
    env = {**os.environ, "HANDS_SOURCE": "phone"}
    if tap:
        env["HANDS_TAP"] = tap
    if alts:  # other hearings of the same audio; hands treats them as hints
        env["HANDS_ALTS"] = json.dumps(alts)
    if getattr(_CURRENT, "seq", None) is not None:  # the phone message number is the utterance id
        env["HANDS_UTTERANCE_ID"] = f"phone-{_CURRENT.seq}"
    _CURRENT.hands_start_ms = int(time.time() * 1000)  # stage 2: just before hands starts
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_S,
                           env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, f"Timed out after {COMMAND_TIMEOUT_S} s.", "That timed out.", False, None, None
    except OSError as e:
        return False, f"Could not start Kai hands: {type(e).__name__}", "I could not start.", False, None, None
    lines = [x for x in (r.stdout or "").splitlines() if x.strip()]
    say, quiet, card, spoken = "", False, None, None
    _CURRENT.private = False
    if lines and lines[-1].startswith(SAY_PREFIX):
        say = lines.pop()[len(SAY_PREFIX):].strip()
        while lines and lines[-1].startswith((QUIET_PREFIX, SPOKEN_PREFIX.strip(), CARD_PREFIX, PRIVATE_PREFIX)):
            line = lines.pop()  # the control lines sit just above PHONE_SAY, in any order
            if line.startswith(PRIVATE_PREFIX):
                _CURRENT.private = True
            elif line.startswith(QUIET_PREFIX):
                quiet = line.endswith("1")
            elif line.startswith(CARD_PREFIX):
                card = _parse_card(line[len(CARD_PREFIX):])
            elif spoken is None:  # the line nearest PHONE_SAY wins
                spoken = line[len(SPOKEN_PREFIX.strip()):].strip()
    ok = r.returncode == 0
    return (ok, (lines[-1] if lines else "No reply.")[:1000], say[:300], bool(quiet and ok), card if ok else None,
            spoken if spoken is None else spoken[:200])


def _clean_phone_ts(raw) -> dict:
    """The phone's optional stage times: {name: epoch ms}. At most 8 short names with whole-number values.
    Anything else is dropped. An old phone sends none."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in list(raw.items())[:8]:
        if isinstance(k, str) and 0 < len(k) <= 24 and isinstance(v, int) and not isinstance(v, bool) and 0 < v < 10**14:
            out[k] = v
    return out


def _stage_times(msg: dict, recv_ms: int, hands_start_ms: int | None) -> dict:
    """Epoch-ms stage times for one command. reply_ms is read now, just before the reply is sent."""
    mac = {"recv_ms": recv_ms, "reply_ms": int(time.time() * 1000)}
    if hands_start_ms is not None:
        mac["hands_start_ms"] = hands_start_ms
    return {"mac_ts": mac, "phone_ts": _clean_phone_ts(msg.get("phone_ts"))}


def _spoken_for(spoken: str | None, quiet: bool, say: str, line: str) -> str:
    """The `spoken` field of a Mac reply. Empty means tone only. A runner that gave none (old hands, a
    timeout) falls back to the short say line, capped at 12 words."""
    if quiet:
        return ""
    if spoken is not None:
        return spoken
    from . import hands_spoken
    return hands_spoken.for_words(say or line[:200])


def _parse_card(raw: str) -> dict | None:
    """The card from hands: exact recipient, text and id, all strings. Anything else is dropped."""
    try:
        c = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(c, dict) or c.get("kind") != "whatsapp":
        return None
    if not all(isinstance(c.get(k), str) and c[k] for k in ("to", "text", "id")):
        return None
    return {"kind": "whatsapp", "to": c["to"][:200], "text": c["text"][:MAX_COMMAND_CHARS * 4], "id": c["id"][:32]}


_CARD_ID = re.compile(r"^[0-9a-f]{4,32}$")


def run_tap(card_id: str, answer: str) -> tuple[bool, str, str, bool, dict | None, str | None]:
    """Answer a WhatsApp card. Only called for a signed confirm message with tap=true."""
    return run_command_spoken("[tap]", tap=f"{card_id}:{answer}")


def run_build_tap(card_id: str, answer: str) -> tuple[bool, str, str, bool, dict | None, str | None]:
    """Answer a build card (Start/Drop, Ready/Not yet). Same shape as run_tap."""
    from datetime import datetime
    from . import builds
    ok, line, say, spoken = builds.answer_card(brain_root(), card_id, answer,
                                               datetime.now().isoformat(timespec="seconds"), time.time())
    return ok, line, say, False, None, spoken


def _arm_build_answer(root, card: dict) -> None:
    """Make his next typed or spoken line the answer to this build question (valid for 1 hour)."""
    try:
        from . import builds, hands_store
        target = builds.card_job(root, card["id"])
        if target:
            hands_store.set_pending(card["text"].split("\n")[0], payload={
                "build_answer": {"project": target[0], "job_id": target[1]}, "ttl": 3600})
    except Exception as e:
        log_event("build_card_error", error=type(e).__name__)


def send_build_cards() -> int:
    """Send a card for each waiting plan or finished build that has none. A card the phone never got
    is forgotten, so the next drain tries again. Returns the number sent."""
    from . import builds
    n = 0
    try:
        root = brain_root()
        cards = builds.issue_cards(root, time.time())
    except Exception as e:  # cards are a courtesy; never break a drain
        log_event("build_card_error", error=type(e).__name__)
        return 0
    for card in cards:
        try:
            line = builds.card_question(card)
            send({"type": "reply", "ok": True, "text": f"{card['to']}: {card['text']}", "say": line,
                  "quiet": False, "spoken": line, "ts": int(time.time()), "confirm": card},
                 ttl=builds.card_ttl(card["kind"]))
            n += 1
            if card["kind"] == "build_question":  # his typed answer goes to this build (hands checks the payload)
                _arm_build_answer(root, card)
        except Exception as e:
            builds.forget_card(root, card["id"])
            log_event("build_card_error", error=type(e).__name__)
    return n


def resend_open_cards() -> int:
    """Send again every card still open on the Mac. Runs when the phone app starts (its `config` ask)."""
    from . import builds
    n = 0
    try:
        cards = builds.open_cards(brain_root(), time.time())
    except Exception as e:  # a courtesy; never break a drain
        log_event("build_card_error", error=type(e).__name__)
        return 0
    for card in cards:
        try:
            ttl = card.pop("ttl")
            line = builds.card_question(card)
            send({"type": "reply", "ok": True, "text": f"{card['to']}: {card['text']}", "say": line,
                  "quiet": True, "spoken": "", "ts": int(time.time()), "confirm": card}, ttl=ttl)
            n += 1
        except Exception as e:
            log_event("build_card_error", error=type(e).__name__)
    return n + resend_nudge_cards()


# --- Smart-reminder cards (spec 2026-11-28-smart-reminders-design.md, block N6) ---
NUDGE_KINDS = ("nudge", "nudge_overdue")
NUDGE_TO = "Reminder"
NUDGE_CARD_TTL_S = 24 * 3600  # the relay holds a card this long
# phone buttons: Done = yes, Snooze = no, Not needed = drop (third answer, block N7)
NUDGE_ANSWERS = {"yes": "done", "no": "snooze", "drop": "drop"}
# card id -> (nudge id, kind, line), for cards sent but not yet in nudges.json
_PENDING_NUDGE: dict[str, tuple[str, str, str]] = {}


def _find_nudge_card(root, card_id: str):
    """(nudge id, row, sent entry) for a card id, else None."""
    from . import nudges
    for nid, row in nudges.load_all(root).items():
        for entry in row.get("sent", []) or []:
            if entry.get("card") == card_id:
                return nid, row, entry
    return None


def has_nudge_card(root, card_id: str) -> bool:
    try:
        return _find_nudge_card(root, card_id) is not None
    except Exception:
        return False


def _nudge_message(kind: str, card_id: str, line: str, *, quiet: bool) -> dict:
    card = {"kind": kind, "id": card_id, "to": NUDGE_TO, "text": line}
    return {"type": "reply", "ok": True, "text": f"{NUDGE_TO}: {line}", "say": line[:200],
            "quiet": quiet, "spoken": "", "ts": int(time.time()), "confirm": card}


def send_nudge_card(kind: str, nudge_id: str, line: str) -> str | None:
    """Send one reminder card to the phone. Returns the card id, or None when it did not go
    (nudge_send then uses a local id; nothing is re-sent for it).
    nudge_send records the sent entry after this returns, so kind and line wait in
    `_PENDING_NUDGE` until `attach_pending_nudge` copies them onto the entry."""
    if kind not in NUDGE_KINDS:
        return None
    card_id = uuid.uuid4().hex[:8]
    try:
        send(_nudge_message(kind, card_id, line, quiet=False), ttl=NUDGE_CARD_TTL_S)
    except Exception as e:  # a courtesy; never break the tick
        log_event("nudge_card_error", error=type(e).__name__)
        return None
    _PENDING_NUDGE[card_id] = (nudge_id, kind, line)
    log_event("nudge_card", nudge=nudge_id, nudge_kind=kind)
    return card_id


def attach_pending_nudge() -> None:
    """Write kind and line onto the sent entries of cards just sent, so a re-send can rebuild them."""
    from . import nudges
    for card_id, (nid, kind, line) in list(_PENDING_NUDGE.items()):
        if _find_nudge_card(brain_root(), card_id) is None:
            continue

        def f(row: dict, card_id=card_id, kind=kind, line=line) -> None:
            for entry in row.get("sent", []):
                if entry.get("card") == card_id:
                    entry["kind"], entry["line"] = kind, line
        try:
            nudges._update(brain_root(), nid, f)
            _PENDING_NUDGE.pop(card_id, None)
        except Exception as e:
            log_event("nudge_card_error", error=type(e).__name__)


def resend_nudge_cards() -> int:
    """Send again each reminder card with no answer, sent today or yesterday. Quiet. Never breaks a drain."""
    from datetime import date, timedelta
    from . import nudges
    n = 0
    try:
        attach_pending_nudge()
        today = date.today()
        rows = nudges.active(brain_root())
    except Exception as e:
        log_event("nudge_card_error", error=type(e).__name__)
        return 0
    for row in rows.values():
        for entry in row.get("sent", []) or []:
            try:
                kind, line = entry.get("kind"), entry.get("line")
                if entry.get("answer") is not None or kind not in NUDGE_KINDS or not line:
                    continue
                if date.fromisoformat(str(entry.get("date"))) < today - timedelta(days=1):
                    continue
                send(_nudge_message(kind, entry["card"], str(line), quiet=True), ttl=NUDGE_CARD_TTL_S)
                n += 1
            except Exception as e:
                log_event("nudge_card_error", error=type(e).__name__)
    return n


def run_nudge_tap(card_id: str, answer: str) -> tuple[bool, str, str, bool, dict | None, str | None]:
    """A signed phone tap on a reminder card. yes = Done, no = Snooze, drop = Not needed.
    Unknown, answered or finished cards are refused. Same tuple shape as run_tap."""
    from datetime import date
    from . import hands_spoken, nudges
    refuse = lambda t: (False, t, t, False, None, hands_spoken.cap(t, "I could not do that."))
    act = NUDGE_ANSWERS.get(answer)
    found = _find_nudge_card(brain_root(), card_id)
    if act is None or found is None:
        return refuse("That reminder card is old.")
    nid, row, entry = found
    if entry.get("answer") is not None or row.get("state") != "active":
        return refuse("That reminder card is old.")
    try:
        nudges.answer_card(brain_root(), nid, card_id, act, date.today())
    except Exception as e:
        log_event("nudge_card_error", error=type(e).__name__)
        return refuse("I could not update that reminder.")
    line = {"done": "Marked done.", "snooze": "Snoozed.", "drop": "Dropped. Not needed."}[act]
    return True, line, line, False, None, hands_spoken.cap(line, "")


def _drain_locked(wait: int, runner=None, tapper=None) -> dict:
    retry_pending_revoke()
    pair = _paired()
    last = int(pair.get("last_seen_seq", 0))
    result = {"received": 0, "rejected": 0, "expired": 0, "alerts": [], "pongs": 0, "commands": 0}
    runner = runner or run_command_spoken
    tapper = tapper or run_tap
    envs = sorted(_poll(pair, last, wait), key=lambda e: e.get("seq", 0))
    top = last
    for env in envs:
        seq = env.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            result["rejected"] += 1
            continue
        top = max(top, seq)
        if not verify_envelope(pair, env):
            result["rejected"] += 1
            log_event("rejected", seq=seq, reason="bad signature")
            continue
        if seq <= last:
            result["rejected"] += 1
            log_event("rejected", seq=seq, reason="replay")
            continue
        if seq > last + 1:
            alert = f"sequence gap: expected {last + 1}, got {seq}"
            result["alerts"].append(alert)
            log_event("alert", reason=alert)
        last = seq
        if int(env.get("expires", 0)) <= time.time():
            result["expired"] += 1
            log_event("expired", seq=seq)
            continue
        try:
            msg = open_envelope(pair, env)
        except PhoneError as e:
            result["rejected"] += 1
            log_event("rejected", seq=seq, reason=str(e))
            continue
        result["received"] += 1
        recv_ms = int(time.time() * 1000)  # stage 1: the Mac has drained and opened this message
        log_event("received", seq=seq, type=msg.get("type"), message=_loggable(msg))
        if msg.get("type") == "ping":
            fresh = _paired()
            fresh["last_seen_seq"] = last
            _save_pair(fresh)
            send(pong_message(seq))
            result["pongs"] += 1
        elif msg.get("type") == "config":  # phone asks for the alert topic; sealed reply, never logged
            fresh = _paired()
            fresh["last_seen_seq"] = last
            _save_pair(fresh)
            send(config_message(seq), ttl=120)
            resend_open_cards()  # app just started: bring back any card it dropped
            send_progress(force=True)  # and the running line
        elif msg.get("type") == "listening":  # mic opened: read now playing once, no reply
            fresh = _paired()
            fresh["last_seen_seq"] = last
            _save_pair(fresh)
            from . import now_playing
            now_playing.refresh_async()
            from . import hands
            hands.prewarm_async()  # one ready claude process for the command he is about to say
        elif msg.get("type") == "command":
            fresh = _paired()
            fresh["last_seen_seq"] = last  # saved first: a crash mid-command never runs it twice
            _save_pair(fresh)
            text = msg.get("text")
            say, quiet, card, spoken = "", False, None, None
            _CURRENT.private = False
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_COMMAND_CHARS:
                ok, line = False, f"Bad command (empty or over {MAX_COMMAND_CHARS} characters)."
            else:
                try:
                    _CURRENT.seq = seq
                    _CURRENT.hands_start_ms = None
                    alts = msg.get("alts")
                    alts = [a for a in alts if isinstance(a, str)][:5] if isinstance(alts, list) else []
                    out = runner(text.strip(), alts) if alts else runner(text.strip())
                    ok, line = out[0], out[1]
                    say = out[2] if len(out) > 2 else ""  # old two-value runners still work
                    quiet = bool(out[3]) if len(out) > 3 else False
                    card = out[4] if len(out) > 4 and isinstance(out[4], dict) else None
                    spoken = out[5] if len(out) > 5 and isinstance(out[5], str) else None
                except Exception as e:  # never lose the reply
                    ok, line = False, f"Kai hands failed: {type(e).__name__}"
                finally:
                    _CURRENT.seq = None
            stages = _stage_times(msg, recv_ms, getattr(_CURRENT, "hands_start_ms", None))
            _CURRENT.hands_start_ms = None
            send({"type": "reply", "ack": seq, "ok": ok, "text": line, "say": say or line[:200],
                  "quiet": quiet, "spoken": _spoken_for(spoken, quiet, say, line), "ts": int(time.time()),
                  "mac_ts": stages["mac_ts"], **({"phone_ts": stages["phone_ts"]} if stages["phone_ts"] else {}),
                  **({"confirm": card} if card else {})}, private=bool(getattr(_CURRENT, "private", False)))
            log_event("stages", seq=seq, **stages)
            result["commands"] += 1
        elif msg.get("type") == "confirm":
            fresh = _paired()
            fresh["last_seen_seq"] = last  # saved first: a crash mid-send never sends twice
            _save_pair(fresh)
            card_id, answer = msg.get("id"), msg.get("answer")
            spoken = None
            _CURRENT.private = False
            if msg.get("tap") is not True:  # only a tap on the card counts; words never do
                ok, line, say = False, "Tap Send on the card.", "Tap Send on the card."
            elif (not isinstance(card_id, str) or not _CARD_ID.match(card_id)
                  or answer not in ("yes", "no", "drop")
                  or (answer == "drop" and not has_nudge_card(brain_root(), card_id))):
                ok, line, say = False, "Bad confirm message.", "That confirm was not valid."
            else:
                try:
                    _CURRENT.seq = seq  # the message number is the run-once id: two taps never share one
                    from . import builds as _builds
                    if has_nudge_card(brain_root(), card_id):  # a reminder card: no model, no hands
                        out = run_nudge_tap(card_id, answer)
                    elif _builds.has_card(brain_root(), card_id):  # a build card: no model, no hands
                        out = run_build_tap(card_id, answer)
                    else:
                        out = tapper(card_id, answer)
                    ok, line, say = out[0], out[1], out[2] if len(out) > 2 else ""
                    spoken = out[5] if len(out) > 5 and isinstance(out[5], str) else None
                except Exception as e:  # never lose the reply, never claim a send
                    ok, line, say = False, f"Kai hands failed: {type(e).__name__}", "Not confirmed."
                finally:
                    _CURRENT.seq = None
            send({"type": "reply", "ack": seq, "ok": ok, "text": line, "say": say or line[:200],
                  "quiet": False, "spoken": _spoken_for(spoken, False, say, line), "ts": int(time.time())},
                 private=bool(getattr(_CURRENT, "private", False)))
            result["commands"] += 1
        elif msg.get("type") in ("call_turn", "call_outcome"):
            fresh = _paired()
            fresh["last_seen_seq"] = last  # saved first: a crash mid-turn never answers an item twice
            _save_pair(fresh)
            from . import call
            cid = msg.get("call") if isinstance(msg.get("call"), str) else ""
            t0 = time.time()
            if msg.get("type") == "call_outcome":
                res = msg.get("result") if isinstance(msg.get("result"), str) else ""
                log_event("call_outcome", seq=seq, ok=call.outcome(brain_root(), cid, res), result=res[:12])
            else:
                text = msg.get("text") if isinstance(msg.get("text"), str) else None
                out = call.turn(brain_root(), cid, text[:MAX_COMMAND_CHARS] if text else None,
                                first=msg.get("first") is True)
                send({"type": "call_reply", "ack": seq, "call": cid, "say": out["say"], "end": bool(out["end"]),
                      "ts": int(time.time())}, ttl=120)
                log_event("call_stage", seq=seq, ms=int((time.time() - t0) * 1000), end=bool(out["end"]))
                result["calls"] = result.get("calls", 0) + 1
        elif msg.get("type") in ("sessions", "tail", "say", "key"):
            fresh = _paired()
            fresh["last_seen_seq"] = last  # saved first: a crash mid-say never types twice
            _save_pair(fresh)
            from . import claude_sessions as cs
            body = cs.handle_phone_message(msg) or {"type": "reply", "ok": False, "text": "unhandled"}
            ttl = cs.READ_REPLY_TTL_S if msg.get("type") not in ("say", "key") else DEFAULT_TTL_S
            send({**body, "ack": seq, "ts": int(time.time())}, ttl=ttl)
            result["claude"] = result.get("claude", 0) + 1
    pair = _paired()
    pair["last_seen_seq"] = max(int(pair.get("last_seen_seq", 0)), last)
    _save_pair(pair)
    if top > 0 and envs:
        _ack(pair, top)
    send_build_cards()
    return result


def _pending_file() -> Path:
    return phone_dir() / "revoke_pending.json"


def _post_revoke(pair_id: str, relay: str) -> bool:
    """Ask the relay to forget one pair. True when the relay confirms (or no longer knows it)."""
    ts = int(time.time())
    try:
        r = _relay_request("POST", relay.rstrip("/") + "/pair/start", "/pair/start", 15, json={
            "pair_id": pair_id, "op": "revoke", "ts": ts,
            "sig": _signed("pair-revoke", pair_id, ts)})
    except (httpx.HTTPError, PhoneError):
        return False
    return r.status_code in (200, 404)


def retry_pending_revoke() -> bool:
    """Retry a saved revoke. True when none is pending or the relay now confirms."""
    p = _pending_file()
    if not p.exists():
        return True
    try:
        note = json.loads(p.read_text())
        pair_id, relay = note["pair_id"], note["relay"]
    except (ValueError, KeyError, TypeError):
        return False
    if not _post_revoke(pair_id, relay):
        return False
    p.unlink(missing_ok=True)
    log_event("revoke_confirmed", pair_id=pair_id)
    return True


def revoke() -> bool:
    """Tell the relay to forget the pair, then delete the local pair file. Returns relay success.

    If the relay is unreachable, a 0600 marker keeps the revoke pending; drain and status retry it."""
    pair = load_pair()
    if not pair:
        return False
    relay = pair.get("relay") or relay_url()
    ok = _post_revoke(pair["pair_id"], relay)
    if not ok:
        _write_private(_pending_file(), json.dumps({"pair_id": pair["pair_id"], "relay": relay}))
    _pair_file().unlink(missing_ok=True)
    log_event("revoked", pair_id=pair["pair_id"], relay_ok=ok)
    return ok


def status() -> dict:
    retry_pending_revoke()
    pending = _pending_file().exists()
    pair = load_pair()
    if not pair:
        return {"state": "unpaired", "revoke": "revoke pending"} if pending else {"state": "unpaired"}
    out = {"state": pair.get("state"), "relay": pair.get("relay"), "pair_id": pair.get("pair_id"),
           "sent": pair.get("send_seq", 0), "last_seen_seq": pair.get("last_seen_seq", 0)}
    if pending:
        out["revoke"] = "revoke pending"
    if pair.get("phone_sign"):
        out["phone_fp"] = fingerprint(pair["phone_sign"], pair["phone_box"])
    return out
