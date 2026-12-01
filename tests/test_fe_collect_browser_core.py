import hashlib

import pytest

from friction_engine import killswitch, paths
from friction_engine.collect_browser import BrowserCollector, query_text, url_shape
from friction_engine.tokens import Tokenizer


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path))


def mk(front, urls):
    it = iter(urls)
    state = {"front": front}

    def run(script):
        v = next(it)
        if isinstance(v, Exception):
            raise v
        return v
    c = BrowserCollector(Tokenizer(b"k" * 32), frontmost=lambda: state["front"], run=run)
    return c, state


def test_shapes_share():
    a = url_shape("https://site.example/in/jane-doe-12ab/?trk=x")
    b = url_shape("https://site.example/in/bob-9f/?trk=y")
    assert a == b == "site.example/in/{ID}/?trk"


def test_shape_ids_and_query_keys():
    assert url_shape("https://A.com/u/12345/x/550e8400-e29b-41d4-a716-446655440000#frag") == "a.com/u/{ID}/x/{ID}"
    assert url_shape("https://a.com/p?z=1&b=2&z=3") == "a.com/p?b&z"
    assert url_shape("https://a.com/docs/guide") == "a.com/docs/guide"
    assert url_shape("https://a.com/v/deadbeef01") == "a.com/v/{ID}"
    assert url_shape("https://a.com/x/Ab3dEf7hIj9kLm0pQ") == "a.com/x/{ID}"


def test_query_text():
    assert query_text("https://s.com/r?q=Hello+World%21&x=1") == "Hello World!"
    assert query_text("https://s.com/r?x=1") is None
    assert query_text("https://s.com/r?keywords=foo") == "foo"


def test_visit_event_and_no_raw_query():
    c, _ = mk("Arc", ["https://a.com/p#x", "https://a.com/p#y", "https://s.com/search?q=  Secret   Thing ", "https://a.com/z"])
    assert c.poll(10.0) == []
    assert c.poll(12.0) == []  # same url, fragment ignored
    evs = c.poll(20.0)
    assert len(evs) == 1 and evs[0].action == "FOCUS" and evs[0].t == 10.0 and evs[0].dwell == 10.0
    assert evs[0].value is None
    evs[0].validate()
    q = c.poll(25.0)[0]
    q.validate()
    assert q.action == "QUERY" and q.t == 20.0
    digest = hashlib.sha256(b"secret thing").hexdigest()
    assert c.tok.lookup(q.value) == digest
    blob = repr(q)
    assert "ecret" not in blob and "s.com" not in blob


def test_not_browser_empty():
    c, _ = mk("Xcode", ["https://a.com"])
    assert c.poll(1.0) == [] and c.last_error is None


def test_osascript_failure():
    c, _ = mk("Safari", [RuntimeError("boom secret")])
    assert c.poll(1.0) == []
    assert c.last_error == "no_permission"


def test_kill_switch():
    c, _ = mk("Arc", ["https://a.com", "https://b.com"])
    c.poll(1.0)
    killswitch.kill(paths.flags_dir(), "t")
    assert c.poll(2.0) == []
