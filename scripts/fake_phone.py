#!/usr/bin/env python3
"""Stand-in phone for block 1a. Independent of agentic_os (own crypto code).

  fake_phone.py pair --payload '<json from `agentic phone pair`>'
  fake_phone.py ping [--text TEXT] [--expires SECONDS]
  fake_phone.py command --text TEXT [--expires SECONDS]
  fake_phone.py sessions
  fake_phone.py tail --pane ID [--n 60]
  fake_phone.py say --pane ID (--text TEXT | --key 1|2|3|Enter|Esc) [--tap]
  fake_phone.py wait [--timeout 60]      # long-poll for the pong or a reply
State: $FAKE_PHONE_DIR (default ~/.config/agentic-os/fake_phone), files mode 0600.
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path

import httpx
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.signing import SigningKey, VerifyKey

D = Path(os.environ.get("FAKE_PHONE_DIR", Path.home() / ".config" / "agentic-os" / "fake_phone"))
b64 = lambda b: base64.b64encode(b).decode()
unb64 = base64.b64decode


def save(name, data):
    D.mkdir(parents=True, exist_ok=True)
    p = D / name
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)


def load(name):
    p = D / name
    return json.loads(p.read_text()) if p.exists() else None


def keys():
    k = load("keys.json")
    if not k:
        k = {"sign": b64(bytes(SigningKey.generate())), "box": b64(bytes(PrivateKey.generate()))}
        save("keys.json", k)
    return SigningKey(unb64(k["sign"])), PrivateKey(unb64(k["box"]))


def fp(sign_pk, box_pk):
    h = hashlib.sha256(unb64(sign_pk) + unb64(box_pk)).hexdigest()[:20]
    return "-".join(h[i:i + 4] for i in range(0, 20, 4))


def sign(label, *parts):
    sk, _ = keys()
    return b64(sk.sign("|".join([label, *map(str, parts)]).encode()).signature)


def canon(e):
    return "|".join(str(e[k]) for k in ("pair_id", "from", "seq", "expires", "nonce", "ciphertext")).encode()


def cmd_pair(a):
    p = json.loads(a.payload)
    sk, bk = keys()
    my_sign, my_box = b64(bytes(sk.verify_key)), b64(bytes(bk.public_key))
    sig = sign("pair-finish", p["pair_id"], my_sign, my_box, p["token"])
    r = httpx.post(p["relay"] + "/pair/finish", timeout=15, json={
        "pair_id": p["pair_id"], "token": p["token"], "phone_sign": my_sign, "phone_box": my_box, "sig": sig})
    if r.status_code != 200:
        sys.exit(f"pair failed: {r.status_code} {r.text}")
    mac = r.json()
    # The QR is scanned in person; the relay is not trusted. Its Mac keys must equal the QR's.
    if (mac.get("mac_sign"), mac.get("mac_box")) != (p.get("sign"), p.get("box")):
        sys.exit("pair refused: relay returned different Mac keys than the pairing code")
    save("pair.json", {"relay": p["relay"], "pair_id": p["pair_id"], "mac_sign": mac["mac_sign"],
                       "mac_box": mac["mac_box"], "send_seq": 0, "last_seen": 0})
    print(f"paired. phone fingerprint: {fp(my_sign, my_box)}  mac fingerprint: {fp(mac['mac_sign'], mac['mac_box'])}")


def _send_msg(a, message, label):
    pr = load("pair.json") or sys.exit("not paired")
    sk, _ = keys()
    pr["send_seq"] = a.seq if a.seq else pr["send_seq"] + 1  # --seq forces a value, for tests
    env = {"pair_id": pr["pair_id"], "from": "phone", "seq": pr["send_seq"],
           "expires": int(time.time()) + a.expires, "nonce": secrets.token_hex(12),
           "ciphertext": b64(SealedBox(PublicKey(unb64(pr["mac_box"]))).encrypt(
               json.dumps(message).encode()))}
    env["sig"] = b64(sk.sign(canon(env)).signature)
    save("pair.json", pr)
    r = httpx.post(pr["relay"] + "/send", json=env, timeout=15)
    print(f"{label} sent seq={env['seq']} status={r.status_code}")
    if r.status_code != 200:
        sys.exit(r.text)


def cmd_ping(a):
    _send_msg(a, {"type": "ping", "text": a.text}, "ping")


def cmd_command(a):
    _send_msg(a, {"type": "command", "text": a.text}, "command")


def cmd_sessions(a):
    _send_msg(a, {"type": "sessions"}, "sessions")


def cmd_tail(a):
    _send_msg(a, {"type": "tail", "pane": a.pane, "n": a.n}, "tail")


def cmd_say(a):
    m = {"type": "say", "pane": a.pane}
    m["text" if a.text is not None else "key"] = a.text if a.text is not None else a.key
    if a.tap:
        m["tap"] = True
    _send_msg(a, m, "say")


def cmd_wait(a):
    pr = load("pair.json") or sys.exit("not paired")
    _, bk = keys()
    deadline = time.time() + a.timeout
    while time.time() < deadline:
        ts = int(time.time())
        r = httpx.get(pr["relay"] + "/poll", timeout=40, params={
            "pair": pr["pair_id"], "from": "phone", "after": pr["last_seen"], "ts": ts,
            "wait": min(25, int(deadline - time.time()) + 1),
            "sig": sign("poll", pr["pair_id"], "phone", pr["last_seen"], ts)})
        if r.status_code != 200:
            sys.exit(f"poll failed: {r.status_code} {r.text}")
        for e in r.json()["messages"]:
            VerifyKey(unb64(pr["mac_sign"])).verify(canon(e), unb64(e["sig"]))  # raises if forged
            msg = json.loads(SealedBox(bk).decrypt(unb64(e["ciphertext"])))
            pr["last_seen"] = max(pr["last_seen"], e["seq"])
            save("pair.json", pr)
            ts = int(time.time())
            httpx.post(pr["relay"] + "/ack", timeout=15, json={
                "pair_id": pr["pair_id"], "from": "phone", "upto": pr["last_seen"], "ts": ts,
                "sig": sign("ack", pr["pair_id"], "phone", pr["last_seen"], ts)})
            extra = f" ok={msg.get('ok')} text={msg.get('text')}" + (f" say={msg['say']}" if msg.get("say") else "") if msg.get("type") == "reply" else ""
            if msg.get("type") in ("sessions_reply", "tail_reply", "say_reply"):
                print(json.dumps(msg, ensure_ascii=False))
            print(f"received seq={e['seq']} type={msg.get('type')} ack={msg.get('ack')}{extra} (signature ok)")
            if msg.get("type") in ("pong", "reply", "sessions_reply", "tail_reply", "say_reply"):
                return
    sys.exit("no pong or reply before timeout")


ap = argparse.ArgumentParser()
sub = ap.add_subparsers(dest="c", required=True)
s = sub.add_parser("pair"); s.add_argument("--payload", required=True); s.set_defaults(f=cmd_pair)
s = sub.add_parser("ping"); s.add_argument("--text", default="ping"); s.add_argument("--expires", type=int, default=7 * 86400); s.add_argument("--seq", type=int, default=0); s.set_defaults(f=cmd_ping)
s = sub.add_parser("command"); s.add_argument("--text", required=True); s.add_argument("--expires", type=int, default=7 * 86400); s.add_argument("--seq", type=int, default=0); s.set_defaults(f=cmd_command)
common = lambda s: (s.add_argument("--expires", type=int, default=7 * 86400), s.add_argument("--seq", type=int, default=0))
s = sub.add_parser("sessions"); common(s); s.set_defaults(f=cmd_sessions)
s = sub.add_parser("tail"); common(s); s.add_argument("--pane", type=int, required=True); s.add_argument("--n", type=int, default=60); s.set_defaults(f=cmd_tail)
s = sub.add_parser("say"); common(s); s.add_argument("--pane", type=int, required=True); g = s.add_mutually_exclusive_group(required=True); g.add_argument("--text"); g.add_argument("--key"); s.add_argument("--tap", action="store_true"); s.set_defaults(f=cmd_say)
s = sub.add_parser("wait"); s.add_argument("--timeout", type=int, default=60); s.set_defaults(f=cmd_wait)
a = ap.parse_args()
a.f(a)
