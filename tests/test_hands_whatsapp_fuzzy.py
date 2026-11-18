"""Stretched or lightly misspelled names: "Mukku" finds "Mukkuuuuu"; no match suggests the closest names."""
import pytest

from agentic_os import hands_whatsapp as wa

PH = [{"label": "mobile", "value": "+91 90000 00001"}]
CONTACTS = [{"name": "Mukkuuuuu", "nickname": "", "phones": PH}, {"name": "Mukesh NHVPS", "nickname": "", "phones": PH},
            {"name": "Rahul Sharma", "nickname": "", "phones": PH}, {"name": "Rahul Verma", "nickname": "", "phones": PH}]


@pytest.fixture(autouse=True)
def alias_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))


@pytest.mark.parametrize("spoken", ["Mukku", "mukku", "Mukkuu", "mukkuuuuu"])
def test_stretched_name_matches_without_asking(spoken):
    found = wa._candidates(CONTACTS, spoken)
    assert [c["name"] for c in found] == ["Mukkuuuuu"]


def test_mukesh_is_not_confused_with_mukku():
    assert [c["name"] for c in wa._candidates(CONTACTS, "Mukesh")] == ["Mukesh NHVPS"]


def test_short_names_never_fuzzy_match():
    assert wa._candidates(CONTACTS, "mu") is None


def test_exact_matches_still_win_first():
    assert [c["name"] for c in wa._candidates(CONTACTS, "Rahul Sharma")] == ["Rahul Sharma"]
    assert len(wa._candidates(CONTACTS, "Rahul")) == 2  # first-name match keeps asking which


def test_no_match_asks_with_closest_names(monkeypatch):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: CONTACTS)
    with pytest.raises(wa.HandsError) as err:
        wa.whatsapp_send({"contact": "Mukhu Bhai", "text": "hi"})
    msg = str(err.value)
    assert msg.startswith("Who is Mukhu Bhai?") and "Closest:" in msg and "Mukkuuuuu" in msg


def test_no_match_and_nothing_close_asks_plainly(monkeypatch):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: CONTACTS)
    with pytest.raises(wa.HandsError) as err:
        wa.whatsapp_send({"contact": "Zebra", "text": "hi"})
    assert str(err.value) == "Who is Zebra?"


def test_remember_name_saves_an_alias_used_next_time(monkeypatch):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: CONTACTS)
    assert wa.remember_name({"alias": "Bro", "contact": "Rahul Sharma"}) == "Saved: Bro is Rahul Sharma"
    assert [c["name"] for c in wa._candidates(CONTACTS, "bro")] == ["Rahul Sharma"]


def test_remember_name_unknown_or_ambiguous_saves_nothing(monkeypatch):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: CONTACTS)
    with pytest.raises(wa.HandsError, match="No contact called"):
        wa.remember_name({"alias": "x", "contact": "Nobody Here"})
    with pytest.raises(wa.HandsError, match="Rahul Sharma or Rahul Verma"):
        wa.remember_name({"alias": "x", "contact": "Rahul"})
    assert wa.get_alias("x") is None


def test_remember_name_is_a_registered_tool():
    from agentic_os import hands
    assert "remember_name" in hands.REGISTRY
