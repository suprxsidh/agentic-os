"""Phone block 1a tests, one per item in the plan's "Tests" list, plus log mode."""
import json
import os
import signal
import stat
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import pytest


def _find_key(obj, name):
    """Return (container, key) for the first dict holding `name`, searching nested JSON."""
    if isinstance(obj, dict):
        if name in obj:
            return obj, name
        for v in obj.values():
            r = _find_key(v, name)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, name)
            if r:
                return r
    return None


def _flip(s):
    return s[:-2] + ("AA" if s[-2:] != "AA" else "BB")


def _two_pings(env):
    env.pair()
    assert env.phone("ping", "--text", "one").returncode == 0
    assert env.phone("ping", "--text", "two").returncode == 0
    sends = [s for s in env.proxy.sends if s[2] // 100 == 2]
    assert len(sends) == 2, f"expected 2 accepted sends, got {env.proxy.sends}"
    return sends


def _post_send(env, body):
    status, data, _ = env.proxy.forward("POST", "/send", body)
    return status, data


# 1
def test_replayed_or_lower_seq_rejected(phone_env):
    first, second = _two_pings(phone_env)
    status, data = _post_send(phone_env, second[1])  # same seq again
    assert status // 100 == 4, f"replay accepted: {status} {data!r}"
    status, data = _post_send(phone_env, first[1])  # lower seq
    assert status // 100 == 4, f"lower seq accepted: {status} {data!r}"


# 2
@pytest.mark.parametrize("field", ["ciphertext", "sig"])
def test_tampered_ciphertext_or_wrong_signature_rejected(phone_env, field):
    env = phone_env
    env.pair()
    # swallow a genuine send so the relay has never seen its seq; then submit a tampered copy
    env.proxy.drop_next_sends = 1
    assert env.phone("ping", "--text", "TAMPER-MARK").returncode == 0
    assert env.proxy.dropped, "no send was captured"
    body = env.proxy.dropped[0]
    doc = json.loads(body)
    hit = _find_key(doc, field)
    assert hit, f"no '{field}' field in sent body: {body[:200]!r}"
    c, k = hit
    assert isinstance(c[k], str), "field is not a string; cannot tamper blindly"
    c[k] = _flip(c[k])
    status, data = _post_send(env, json.dumps(doc).encode())
    assert status // 100 == 4, f"tampered {field} accepted: {status} {data!r}"
    env.mac("drain")
    assert "TAMPER-MARK" not in env.log_text()
    # control: the untouched original is accepted, so the rejection was due to the tamper
    status, data = _post_send(env, body)
    assert status // 100 == 2, f"genuine envelope refused: {status} {data!r}"


# 3a
def test_expired_message_not_returned_by_relay(phone_env):
    env = phone_env
    env.pair()
    env.mac("drain")  # leaves a real signed Mac poll (after=0) in the proxy record
    poll = [q for q in env.proxy.reqs if q["path"].startswith("/poll") and "from=mac" in q["path"]][-1]

    def raw_poll():
        st, data, _ = env.proxy.forward("GET", poll["path"], b"", poll["headers"])
        return st, json.loads(data)

    assert env.phone("ping", "--text", "EXP-A", "--expires", "2").returncode == 0
    st, doc = raw_poll()  # control: message is there before it expires
    assert st == 200 and doc["messages"], f"control failed: {st} {doc}"
    time.sleep(3)
    st, doc = raw_poll()
    assert st == 200 and doc["messages"] == [], f"expired message still returned: {doc}"


# 3b
def test_expired_message_dropped_by_relay_before_mac_sees_it(phone_env):
    env = phone_env
    env.pair()
    assert env.phone("ping", "--text", "EXP-B-MARK", "--expires", "3").returncode == 0
    time.sleep(5)  # Mac was offline the whole time
    r = env.mac("drain")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "EXP-B-MARK" not in env.log_text()
    assert "pongs 0" in r.stdout, r.stdout
    assert '"kind": "sent"' not in env.log_text()


# 4
def test_sequence_gap_raises_alert(phone_env):
    env = phone_env
    env.pair()
    env.proxy.drop_next_sends = 1  # relay never sees seq N
    assert env.phone("ping", "--text", "lost").returncode == 0
    assert env.phone("ping", "--text", "after-gap").returncode == 0  # seq N+1
    r = env.mac("drain")
    assert "ALERT: sequence gap: expected 1, got 2" in r.stdout, r.stdout + r.stderr
    assert "received 1, pongs 1, rejected 0, expired 0" in r.stdout, r.stdout
    log = [json.loads(x) for x in env.log_text().splitlines()]
    assert {"kind": "alert", "reason": "sequence gap: expected 1, got 2"}.items() <= \
        next(x for x in log if x["kind"] == "alert").items()


# 5
def test_relay_stores_no_plaintext(phone_env):
    env = phone_env
    env.pair()
    marker = "PLAINTEXT-MARKER-7f3a9c1e"
    assert env.phone("ping", "--text", marker).returncode == 0
    # the wire must not carry it either
    assert all(marker.encode() not in b for _, b, _ in env.proxy.sends)
    files = [p for p in env.relay_state.rglob("*") if p.is_file()]
    assert files, "relay persisted nothing; test cannot inspect storage"
    for p in files:
        assert marker.encode() not in p.read_bytes(), f"plaintext found in {p}"
    # sanity: the Mac can read it after drain
    env.mac("drain")
    assert marker in env.log_text()


# 6
def test_offline_messages_arrive_in_order_on_drain(phone_env):
    env = phone_env
    env.pair()
    marks = ["ORD-ALPHA", "ORD-BRAVO", "ORD-CHARLIE", "ORD-DELTA"]
    for m in marks:  # Mac does not drain meanwhile
        assert env.phone("ping", "--text", m).returncode == 0
    assert env.log_text().count("ORD-") == 0
    r = env.mac("drain")
    assert r.returncode == 0, r.stdout + r.stderr
    text = env.log_text()
    pos = [text.find(m) for m in marks]
    assert all(p >= 0 for p in pos), f"missing messages in log:\n{text}"
    assert pos == sorted(pos), f"out of order: {pos}"


# 7
def test_revoke_refuses_old_phone(phone_env):
    env = phone_env
    env.pair()
    assert env.phone("ping", "--text", "before").returncode == 0
    env.mac("drain")
    assert env.phone("wait", "--timeout", "10").returncode == 0  # records a real phone poll
    poll = [q for q in env.proxy.reqs if "from=phone" in q["path"] and q["path"].startswith("/poll")][-1]
    send = [q for q in env.proxy.reqs if q["path"] == "/send" and json.loads(q["body"])["from"] == "phone"][-1]
    r = env.mac("revoke")
    assert r.returncode == 0, r.stdout + r.stderr
    st, data, _ = env.proxy.forward("GET", poll["path"], b"", poll["headers"])
    assert st == 404, f"old phone poll got {st} {data!r}"
    st, data, _ = env.proxy.forward("POST", "/send", send["body"], send["headers"])
    assert st == 404, f"old phone send got {st} {data!r}"
    p = env.phone("ping", "--text", "AFTER-REVOKE")
    env.mac("drain")
    assert "AFTER-REVOKE" not in env.log_text(), p.stdout


# 8
def test_log_file_mode_is_0600(phone_env):
    env = phone_env
    env.pair()
    assert env.phone("ping", "--text", "logmode").returncode == 0
    env.mac("drain")
    assert env.log.exists(), "no log file written"
    assert stat.S_IMODE(env.log.stat().st_mode) == 0o600


# ---- round 2 ----

def _pair_id(env):
    return json.loads(env.mac_dir.joinpath("pair.json").read_text())["pair_id"]


def test_pairing_token_cannot_be_reused(phone_env):
    env = phone_env
    env.pair()
    fin = [q for q in env.proxy.reqs if q["path"] == "/pair/finish"][0]
    st, data, _ = env.proxy.forward("POST", "/pair/finish", fin["body"], fin["headers"])
    assert st // 100 == 4, f"token reuse accepted: {st} {data!r}"


def test_key_dir_modes(phone_env):
    env = phone_env
    env.pair()
    assert stat.S_IMODE(env.mac_dir.stat().st_mode) == 0o700
    files = [p for p in env.mac_dir.iterdir() if p.is_file()]
    assert files, "no key files written"
    for p in files:
        assert stat.S_IMODE(p.stat().st_mode) == 0o600, p.name
    assert {"keys.json", "pair.json"} <= {p.name for p in files}


def test_cross_pair_access_refused(harness):
    a, b = harness.env("a"), harness.env("b")
    a.pair()
    b.pair()
    pid_a, pid_b = _pair_id(a), _pair_id(b)
    assert pid_a != pid_b
    assert a.phone("ping", "--text", "A-SECRET").returncode == 0
    assert a.phone("wait", "--timeout", "3").returncode in (0, 1)
    reqs = harness.proxy.reqs
    send = [q for q in reqs if q["path"] == "/send" and pid_a in q["body"].decode()
            and json.loads(q["body"])["from"] == "phone"][-1]
    poll = [q for q in reqs if q["path"].startswith("/poll") and pid_a in q["path"]
            and "from=phone" in q["path"]][-1]
    doc = json.loads(send["body"])
    doc["pair_id"] = pid_b
    st, data, _ = harness.proxy.forward("POST", "/send", json.dumps(doc).encode(), send["headers"])
    assert st // 100 == 4, f"A sent into B's pair: {st} {data!r}"
    st, data, _ = harness.proxy.forward("GET", poll["path"].replace(pid_a, pid_b), b"", poll["headers"])
    assert st // 100 == 4, f"A polled B's pair: {st} {data!r}"
    b.mac("drain")
    assert "A-SECRET" not in b.log_text()


def test_seq_jump_above_10000_gets_400(phone_env):
    env = phone_env
    env.pair()
    assert "status=200" in env.phone("ping", "--seq", "1").stdout
    out = env.phone("ping", "--seq", "20000", "--text", "JUMP").stdout
    assert "status=400" in out, out
    out = env.phone("ping", "--seq", "2").stdout
    assert "status=200" in out, out


def test_revoke_pending_when_relay_down(harness):
    env = harness.env("a")
    env.pair()
    harness.relay.stop()
    r = env.mac("revoke")
    assert r.returncode == 0, r.stdout + r.stderr
    st = env.mac("status")
    assert "revoke pending" in st.stdout, st.stdout + st.stderr
    markers = [p for p in env.mac_dir.iterdir() if p.is_file() and p.name not in ("keys.json", "pair.json")]
    assert len(markers) == 1, [p.name for p in env.mac_dir.iterdir()]
    assert stat.S_IMODE(markers[0].stat().st_mode) == 0o600
    harness.relay.start()  # same port and state dir
    st = env.mac("status")
    assert "revoke pending" not in st.stdout, st.stdout
    assert not markers[0].exists(), "marker still present after relay came back"


def test_pair_create_rate_limit(harness):
    nseen = 0
    for i in range(11):
        env = harness.env(f"r{i}")
        p = subprocess.Popen(["uv", "run", "agentic", "phone", "pair"], cwd=ROOT, env=env.env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.time() + 12  # a failed create may keep the CLI waiting; do not block on it
        while time.time() < end and p.poll() is None:
            if any(q["path"] == "/pair/start" for q in harness.proxy.reqs[nseen:]):
                time.sleep(1)
                break
            time.sleep(0.2)
        nseen = len(harness.proxy.reqs)
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        p.wait(timeout=10)
    creates = [q["status"] for q in harness.proxy.reqs
               if q["path"] == "/pair/start" and b'"op":"create"' in q["body"].replace(b" ", b"")]
    assert creates == [200] * 10 + [429], creates
