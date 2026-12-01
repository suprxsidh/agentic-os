import json
import os
import time

import pytest

from friction_engine import __main__ as cli
from friction_engine import present
from friction_engine.findings import Finding
from friction_engine.offers import Offers, offer_id

NAME = "Zed Quill"
T1 = "tok_" + "a1" * 6
T2 = "tok_" + "c3" * 6
MAP = {T1: ("person", NAME)}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))
    monkeypatch.setenv("FRICTION_ENGINE_NO_TMUTIL", "1")
    return tmp_path


def payload(tok):
    return {"v": 1, "primitive": "open-loop", "tokens": [tok], "actions": ["SEND"],
            "counts": {"gap_hours": 8, "touches": 20}}


def test_known_token_resolves_in_notification():
    sent = []
    k = present.present("open-loop:" + T1, payload(T1), MAP, sent.append)
    assert k == "detailed"
    assert NAME in sent[0] and "waited about 8 h" in sent[0]
    assert sent[0].endswith("Offer " + offer_id("open-loop:" + T1))


def test_unknown_token_falls_back_to_generic():
    sent = []
    k = present.present("open-loop:" + T2, payload(T2), MAP, sent.append)
    assert k == "generic"
    assert NAME not in sent[0] and T2 not in sent[0]
    assert "Open the audit view?" in sent[0] and "Offer " in sent[0]


def test_presenter_writes_no_resolved_string_to_disk(home, capsys):
    fe = home / "fe"
    fe.mkdir()
    (fe / "outbox").mkdir()
    present.present("open-loop:" + T1, payload(T1), MAP, lambda t: None)
    for root, _, files in os.walk(home):
        for f in files:
            assert NAME.encode() not in open(os.path.join(root, f), "rb").read()
    cap = capsys.readouterr()
    assert NAME not in cap.out + cap.err


def test_load_token_map_empty_without_store():
    assert present.load_token_map() == {}


def _offer(tmp_path, t):
    sent = []
    o = Offers(tmp_path, sent.append, lambda: t)
    f = Finding("open-loop", 1.0, tokens=(T1,), actions=("SEND",),
                counts={"gap_hours": 3, "touches": 3})
    return o, f, sent


def test_live_text_ends_with_offer_id(tmp_path):
    o, f, sent = _offer(tmp_path, time.mktime((2026, 3, 3, 10, 0, 0, 0, 0, -1)))
    o.handle([f])
    assert sent[0].endswith("Offer " + offer_id(f.key))


def test_offers_and_mute_cli_stop_same_key(tmp_path, capsys):
    base = tmp_path / "fe"
    t = time.mktime((2026, 3, 3, 10, 0, 0, 0, 0, -1))
    o, f, sent = _offer(base, t)
    o.handle([f])
    assert cli.main(["offers"]) == 0
    out = capsys.readouterr().out
    oid = offer_id(f.key)
    assert oid in out and NAME not in out and T1 not in out
    assert cli.main(["mute", oid]) == 0
    assert cli.main(["mute", "deadbeef"]) == 1
    capsys.readouterr()
    o2, _, sent2 = _offer(base, t + 30 * 86400)
    o2.handle([f])
    assert sent2 == []
    assert cli.main(["offers"]) == 0
    assert oid not in capsys.readouterr().out
