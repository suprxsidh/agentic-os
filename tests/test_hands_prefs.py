"""Step 2 of the Kai generic fixes: one defaults store (prefs.json keyed by site host or app name)."""
import json
import logging

import pytest

from agentic_os import hands_prefs

NEW = {"incognito_space": "IITM",
       "netflix.com": {"space": "Suprasidh", "profile": "Parents",
                       "profiles": {"Parents": "PAR1", "Kids": "KID2"},
                       "profile_url": "https://www.netflix.com/SwitchProfile?tkn={id}"},
       "mail.google.com": {"space": "Suprasidh"}}
OLD = {"netflix": {"default_profile": "Parents", "profiles": {"Parents": "PAR1", "Kids": "KID2"}}}


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    f = tmp_path / "prefs.json"
    monkeypatch.setenv("HANDS_PREFS", str(f))
    return f


def test_new_shape_loads_by_host(prefs):
    prefs.write_text(json.dumps(NEW))
    assert hands_prefs.site("https://www.netflix.com/browse")["profile"] == "Parents"
    assert hands_prefs.site("https://mail.google.com/mail/u/0/")["space"] == "Suprasidh"
    assert hands_prefs.site("https://calendar.google.com/") == {}
    assert hands_prefs.incognito_space() == "IITM"


def test_old_netflix_shape_is_read_as_the_new_one(prefs):
    prefs.write_text(json.dumps(OLD))
    nf = hands_prefs.site("https://www.netflix.com/")
    assert nf["profile"] == "Parents" and nf["profiles"] == {"Parents": "PAR1", "Kids": "KID2"}
    assert nf["profile_url"] == "https://www.netflix.com/SwitchProfile?tkn={id}"


@pytest.mark.parametrize("content", [None, "{not json", "[1, 2]"])
def test_missing_or_broken_file_is_empty(prefs, content):
    if content is not None:
        prefs.write_text(content)
    assert hands_prefs.site("https://www.netflix.com/") == {}
    assert hands_prefs.incognito_space() is None
    assert hands_prefs.context() == {"defaults": {}}


def test_broken_file_warns(prefs, caplog):
    prefs.write_text("{not json")
    with caplog.at_level(logging.WARNING):
        hands_prefs.load()
    assert "prefs" in caplog.text


def test_bad_site_entries_are_dropped(prefs):
    prefs.write_text(json.dumps({"a.com": "x", "b.com": {"profiles": "no", "space": "S"}}))
    assert hands_prefs.site("https://a.com/") == {}
    assert hands_prefs.site("https://b.com/") == {"space": "S"}


def test_context_has_names_never_ids(prefs):
    prefs.write_text(json.dumps(NEW))
    ctx = hands_prefs.context()
    text = json.dumps(ctx)
    for secret in ("PAR1", "KID2", "SwitchProfile", "tkn"):
        assert secret not in text
    assert ctx["defaults"]["netflix.com"] == {"space": "Suprasidh", "profile": "Parents",
                                              "profiles": ["Kids", "Parents"]}
    assert ctx["defaults"]["mail.google.com"] == {"space": "Suprasidh"}
    assert ctx["incognito_space"] == "IITM"


def test_context_from_old_shape_never_has_ids(prefs):
    prefs.write_text(json.dumps(OLD))
    assert "PAR1" not in json.dumps(hands_prefs.context())


def test_profile_url_fills_id_and_quotes_it(prefs):
    prefs.write_text(json.dumps({"x.com": {"profile": "A", "profiles": {"A": "a b&c"},
                                           "profile_url": "https://x.com/p?id={id}"}}))
    url, name = hands_prefs.profile_url("https://x.com/", "")
    assert (url, name) == ("https://x.com/p?id=a+b%26c", "A")


def test_profile_url_unknown_profile_raises_without_ids(prefs):
    prefs.write_text(json.dumps(NEW))
    with pytest.raises(Exception) as e:
        hands_prefs.profile_url("https://www.netflix.com/", "Grandma")
    assert "Grandma" in str(e.value) and "PAR1" not in str(e.value) and "Kids, Parents" in str(e.value)


def test_profile_url_none_when_site_has_no_profile_url(prefs):
    prefs.write_text(json.dumps(NEW))
    assert hands_prefs.profile_url("https://mail.google.com/", "") is None


def test_migrate_file_backs_up_and_writes_new_shape(prefs, tmp_path):
    prefs.write_text(json.dumps(OLD))
    bak = tmp_path / "prefs.json.bak-test"
    hands_prefs.migrate_file(prefs, bak, space="Suprasidh", extra={"mail.google.com": {"space": "Suprasidh"}},
                             incognito_space="IITM")
    assert json.loads(bak.read_text()) == OLD
    new = json.loads(prefs.read_text())
    assert set(new) == {"incognito_space", "netflix.com", "mail.google.com"}
    assert new["netflix.com"]["space"] == "Suprasidh" and new["netflix.com"]["profiles"]["Parents"] == "PAR1"
    assert "netflix" not in new
    # and the new file reads the same as the old one did
    assert hands_prefs.site("https://www.netflix.com/")["profile"] == "Parents"
