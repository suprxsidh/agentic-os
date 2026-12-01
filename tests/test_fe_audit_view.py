import hashlib
import json
import stat

from friction_engine import audit

T1, T2, T3 = "tok_" + "a" * 12, "tok_" + "b" * 12, "tok_" + "c" * 12
RAW = {T1: "alice@example.com", T2: "<b>x</b>"}
lookup = RAW.get


def _w(box, state, id_, created, payload, reason=None):
    d = box / state
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{id_}.json").write_text(json.dumps(
        {"id": id_, "created": created, "payload": payload, "reason": reason}))


def make(box, approved=1):
    _w(box, "pending", "p1", 3.0, {"primitive": "carry", "a": T1, "b": T3})
    for i in range(approved):
        _w(box, "approved", f"a{i}", 1.0 + i / 100, {"primitive": "re-type", "v": T2})
    _w(box, "blocked", "b1", 2.0, {"primitive": "relocate"}, "private")
    (box / "pending" / "bad.json").write_text("{not json")
    (box / "audit.jsonl").write_text("")
    return box


def snap(box):
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(box.rglob("*")) if p.is_file()}


def test_load_sorted_and_corrupt(tmp_path):
    es = audit.load_entries(make(tmp_path))
    assert [e["id"] for e in es if e["state"] != "unreadable"][0] == "p1"
    assert [e["created"] for e in es] == sorted((e["created"] for e in es), reverse=True)
    bad = [e for e in es if e["id"] == "bad"]
    assert bad and bad[0]["state"] == "unreadable"
    assert {e["state"] for e in es} == {"pending", "approved", "blocked", "unreadable"}


def test_plain_form_marks_unknown():
    out = audit.plain_form({"a": T1, "l": [f"x {T3} y"]}, lookup)
    assert out == {"a": "alice@example.com", "l": ["x ? y"]}


def test_html_clean_and_escaped(tmp_path):
    es = audit.load_entries(make(tmp_path))
    h = audit.render_html(es, lookup)
    for bad in ("http://", "https://", "<script", "src=", "@import"):
        assert bad not in h
    assert "<b>x</b>" not in h and "&lt;b&gt;x&lt;/b&gt;" in h
    assert "python -m friction_engine approve p1" in h
    assert "python -m friction_engine block p1" in h
    assert "friction_engine approve a0" not in h
    assert audit.BANNER in h


def test_text_view(tmp_path):
    t = audit.render_text(audit.load_entries(make(tmp_path)), lookup)
    assert audit.BANNER in t and "alice@example.com" in t and T1 in t
    assert "carry" in t and "private" in t


def test_read_only(tmp_path):
    box = make(tmp_path)
    before = snap(box)
    es = audit.load_entries(box)
    audit.render_text(es, lookup)
    audit.render_html(es, lookup)
    audit.write_html(es, lookup, tmp_path.parent / "out_audit.html")
    assert snap(box) == before


def test_write_mode(tmp_path):
    p = tmp_path / "o.html"
    audit.write_html([], lookup, p)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_hand_approval_flag(tmp_path):
    a = tmp_path / "a"
    es = audit.load_entries(make(a, approved=19))
    assert "Hand approval is ON" in audit.summary(es)
    b = tmp_path / "b"
    _w(b, "pending", "p", 1.0, {})
    for i in range(20):
        _w(b, "approved", f"a{i}", 2.0 + i, {})
    assert "Hand approval is OFF" in audit.summary(audit.load_entries(b))
    _w(b, "blocked", "x", 1.0, {})
    assert "Hand approval is ON" in audit.summary(audit.load_entries(b))
