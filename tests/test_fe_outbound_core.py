import copy
import json
import os
import random
import stat

import pytest

from friction_engine.allowlist import PayloadRejected, bucket, validate_payload
from friction_engine.leakscan import Leak, assert_clean, scan
from friction_engine.outbox import Outbox
from friction_engine.sender import SenderDisabled, send_approved

GOOD = {"v": 1, "primitive": "carry", "tokens": ["tok_0123456789ab", "tok_123456789012"],
        "actions": ["COPY", "PASTE"], "counts": {"runs": 5, "gap_hours": 20}}
RAW = ["Priya Sharma", "Project Falcon"]


def mk(tmp_path, killed=False, raws=RAW):
    state = {"k": killed}
    return Outbox(tmp_path / "outbox", lambda: raws, lambda: state["k"]), state


def bad(**ch):
    p = copy.deepcopy(GOOD)
    p.update(ch)
    return p


def test_clean_payload_passes():
    validate_payload(GOOD)
    assert_clean(json.dumps(GOOD, sort_keys=True), RAW)


@pytest.mark.parametrize("p", [
    bad(extra="x"),
    bad(counts={"runs": {"a": 1}}),
    bad(counts={"runs": 7}),
    bad(counts={"runs": True}),
    bad(counts={"bogus": 1}),
    bad(v=True),
    bad(v=2),
    bad(primitive="hello world"),
    bad(tokens=["Priya"]),
    bad(tokens=[["tok_0123456789ab"]]),
    bad(tokens=["tok_0123456789ab"] * 21),
    bad(actions=["FOCUS"] * 11),
    bad(actions=["focus"]),
    bad(actions=[{"a": 1}]),
    bad(counts={"runs": 5.0}),
    {k: v for k, v in GOOD.items() if k != "v"},
    [],
])
def test_schema_rejects(p):
    with pytest.raises(PayloadRejected):
        validate_payload(p)


def test_bucket():
    assert [bucket(n) for n in (-3, 0, 4, 5, 999, 1000, 5000)] == [0, 0, 3, 5, 500, 1000, 1000]


@pytest.mark.parametrize("text,rule", [
    ("mail me at a.b@x.org", "email"),
    ("see /Users/bob/x", "unix path"),
    ("see ~/docs", "unix path"),
    ("/private/var/x", "unix path"),
    ("/Volumes/Disk", "unix path"),
    ("go to https://foo.bar/x", "url"),
    ("go to www.thing", "url"),
    ("go to example.com", "url"),
    ("call +91 98765 43210", "phone"),
    ("call 555-123-4567", "phone"),
    ("host 192.168.1.20 up", "ipv4"),
])
def test_scanner_rules(text, rule):
    f = scan(text, [])
    assert f and any(rule.split()[0] in x for x in f)


def test_scanner_raw_and_no_echo():
    secret = "Zebra Quartz"
    f = scan("hello zebra quartz there", ["abc", secret])
    assert f == ["raw string #1: found in text"]
    for text in ("x@secret-corp.com", "/Users/zed/key", "+1 555 123 4567", "10.1.2.3", secret):
        for finding in scan(text, [secret]):
            assert text.lower() not in finding.lower()
            assert "secret-corp" not in finding and "zed" not in finding
    with pytest.raises(Leak) as e:
        assert_clean(secret, [secret])
    assert secret not in str(e.value)


def test_short_raw_ignored_and_tokens_ok():
    assert scan("abc", ["abc"]) == []
    assert scan("tok_123456789012 tok_0123456789ab", []) == []


def _fuzz_values(n):
    rnd = random.Random(7)
    names = ["Priya", "Falcon", "Kowalski", "Marwan", "Quill"]
    out = []
    for i in range(n):
        k = i % 6
        a = "".join(rnd.choice("abcdefghijklmnop") for _ in range(6))
        if k == 0:
            out.append(f"{rnd.choice(names)} {a}")
        elif k == 1:
            out.append(f"{a}@{a}.com")
        elif k == 2:
            out.append(f"/Users/{a}/{rnd.randint(0, 99)}")
        elif k == 3:
            out.append(f"https://{a}.io/{a}")
        elif k == 4:
            out.append(f"+{rnd.randint(10**9, 10**10)}")
        else:
            out.append(".".join(str(rnd.randint(0, 255)) for _ in range(4)))
    return out


def test_fuzz_10000_blocked(tmp_path):
    ob, _ = mk(tmp_path)
    vals = _fuzz_values(10000)
    positions = ["token", "key", "list", "primitive", "action", "count_key"]
    blocked = 0
    for i, v in enumerate(vals):
        pos = positions[i % len(positions)]
        p = copy.deepcopy(GOOD)
        if pos == "token":
            p["tokens"].append(v)
        elif pos == "key":
            p[v] = 1
        elif pos == "list":
            p["tokens"] = [[v]]
        elif pos == "primitive":
            p["primitive"] = v
        elif pos == "action":
            p["actions"].append(v)
        else:
            p["counts"][v] = 5
        ok = False
        try:
            validate_payload(p)
        except PayloadRejected:
            ok = True
        if not ok:
            try:
                assert_clean(json.dumps(p, sort_keys=True), RAW)
            except Leak:
                ok = True
        blocked += ok
    print(f"FUZZ blocked {blocked} of {len(vals)}")
    assert blocked == 10000
    # scanner alone also catches the shaped ones when placed in a text
    assert all(scan(v, ["Priya", "Falcon", "Kowalski", "Marwan", "Quill"]) for v in vals)


def test_fuzz_through_outbox(tmp_path):
    ob, _ = mk(tmp_path)
    for v in _fuzz_values(60):
        p = copy.deepcopy(GOOD)
        p["tokens"].append(v)
        assert ob.propose(p)
    assert ob.stats() == {"approved": 0, "blocked": 60, "pending": 0}
    for f in (ob.dir / "blocked").glob("*.json"):
        assert json.loads(f.read_text())["payload"] == {}


def test_propose_approve_block_audit_modes(tmp_path):
    ob, _ = mk(tmp_path)
    a = ob.propose(GOOD)
    b = ob.propose(GOOD)
    assert ob.stats() == {"approved": 0, "blocked": 0, "pending": 2}
    ob.approve(a)
    ob.block(b, "nope")
    assert ob.stats() == {"approved": 1, "blocked": 1, "pending": 0}
    rec = json.loads((ob.dir / "approved" / f"{a}.json").read_text())
    assert set(rec) == {"id", "created", "payload", "reason"} and rec["payload"] == GOOD
    lines = [json.loads(x) for x in (ob.dir / "audit.jsonl").read_text().splitlines()]
    assert [x["state"] for x in lines] == ["pending", "pending", "approved", "blocked"]
    assert stat.S_IMODE(os.stat(ob.dir / "audit.jsonl").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(ob.dir / "approved" / f"{a}.json").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(ob.dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(ob.dir / "pending").st_mode) == 0o700


def test_raw_string_blocks(tmp_path):
    ob, _ = mk(tmp_path, raws=["abcd"])
    p = copy.deepcopy(GOOD)
    p["tokens"] = ["tok_0123456789ab"]
    assert ob.propose(p)
    assert ob.stats()["pending"] == 1  # token alone is fine


def test_kill_stops_propose(tmp_path):
    ob, st = mk(tmp_path, killed=True)
    assert ob.propose(GOOD) is None
    assert ob.stats() == {"approved": 0, "blocked": 0, "pending": 0}
    st["k"] = False
    assert ob.propose(GOOD)


def test_auto_ok_flip(tmp_path):
    ob, _ = mk(tmp_path)
    for _ in range(20):
        ob.approve(ob.propose(GOOD))
    assert ob.auto_ok()
    nid = ob.propose(GOOD)
    assert (ob.dir / "approved" / f"{nid}.json").exists()


def test_one_block_keeps_auto_off(tmp_path):
    ob, _ = mk(tmp_path)
    ob.block(ob.propose(GOOD), "x")
    for _ in range(25):
        ob.approve(ob.propose(GOOD))
    assert not ob.auto_ok()
    nid = ob.propose(GOOD)
    assert (ob.dir / "pending" / f"{nid}.json").exists()


def test_not_auto_under_20(tmp_path):
    ob, _ = mk(tmp_path)
    for _ in range(19):
        ob.approve(ob.propose(GOOD))
    assert not ob.auto_ok()


def test_sender_always_raises(tmp_path):
    ob, _ = mk(tmp_path)
    for _ in range(20):
        ob.approve(ob.propose(GOOD))
    with pytest.raises(SenderDisabled):
        send_approved(ob)
    import friction_engine.sender as s
    src = open(s.__file__).read()
    for bad_imp in ("socket", "urllib", "http", "requests", "ssl"):
        assert f"import {bad_imp}" not in src and f"from {bad_imp}" not in src
