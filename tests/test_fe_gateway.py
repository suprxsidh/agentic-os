import random
import string

import pytest

from friction_engine import llm_gateway as gw

NAME = "Zed Quill"
EMAIL = "zq@example.test"
T1, T2 = "tok_" + "a1" * 6, "tok_" + "b2" * 6
MAP = {T1: ("person", NAME), T2: ("thread", EMAIL)}


def summ(**kw):
    d = {"primitive": "open-loop", "counts": {"gap_hours": 8, "touches": 21},
         "tokens": [T1, T2]}
    d.update(kw)
    return d


def test_tokens_become_placeholders_not_names():
    out = gw.prepare(summ(), MAP)
    assert "<PERSON_1>" in out and "<ITEM_2>" in out
    assert NAME not in out and EMAIL not in out and T1 not in out
    assert "open-loop" in out and "gap_hours=5" in out and "touches=20" in out


def test_counts_are_bucketed():
    out = gw.prepare(summ(counts={"touches": 21}), MAP)
    assert "touches=21" not in out
    from friction_engine.allowlist import bucket
    assert f"touches={bucket(21)}" in out


def test_planted_raw_string_raises_blocked_with_count_only(caplog):
    with pytest.raises(gw.Blocked) as e:
        gw._check(f"Pattern: x. note {NAME}", {NAME})
    assert NAME not in str(e.value)
    assert NAME not in caplog.text


def test_unknown_primitive_blocked():
    with pytest.raises(gw.Blocked) as e:
        gw.prepare(summ(primitive=f"open-loop {NAME}"), MAP)
    assert NAME not in str(e.value)


def test_fuzz_1000_raw_strings_no_leak():
    rng = random.Random(7)
    leaks = 0
    for i in range(1000):
        raw = "".join(rng.choice(string.ascii_letters + string.digits + " @.-_/")
                      for _ in range(rng.randint(4, 24)))
        tok = "tok_%012x" % i
        out = gw.prepare(summ(tokens=[tok]), {tok: ("item", raw)})
        if raw.lower() in out.lower():
            leaks += 1
        with pytest.raises(gw.Blocked):
            gw._check(out + " " + raw, {raw})
    assert leaks == 0


def test_loads_map_from_store_when_none(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))
    out = gw.prepare(summ(tokens=[]))
    assert out.startswith("Pattern: open-loop")
