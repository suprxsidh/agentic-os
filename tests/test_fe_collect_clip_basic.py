import hashlib
import pytest
from friction_engine.tokens import Tokenizer
from friction_engine.collect_clip import ClipCollector, classify_text


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))


class PB:
    def __init__(self):
        self.count = 1
        self.items = {}

    def changeCount(self):
        return self.count

    def types(self):
        return list(self.items)

    def stringForType_(self, t):
        v = self.items.get(t)
        return v if isinstance(v, str) else None

    def dataForType_(self, t):
        v = self.items.get(t)
        return v if isinstance(v, bytes) else None

    def set(self, **items):
        self.count += 1
        self.items = {k.replace("_", "."): v for k, v in items.items()}


def setup(front="Safari"):
    pb = PB()
    tok = Tokenizer(b"k" * 32)
    return pb, tok, ClipCollector(tok, pasteboard=pb, frontmost=lambda: front)


SECRET = "my secret password text"


def test_first_poll_silent_and_no_change():
    pb, tok, c = setup()
    assert c.poll(1.0) == []
    assert c.poll(2.0) == []


def test_text_copy_no_content_leak():
    pb, tok, c = setup()
    c.poll(1.0)
    pb.items = {"public.utf8-plain-text": SECRET}
    pb.count += 1
    ev = c.poll(2.0)
    assert len(ev) == 1
    e = ev[0]
    e.validate()
    assert e.action == "COPY" and e.source == "clip"
    assert tok.lookup(e.app) == "Safari"
    assert tok.lookup(e.value) == hashlib.sha256(SECRET.encode()).hexdigest()
    assert tok.lookup(e.shape) == "text_short"
    for raw in tok.raw_strings():
        assert SECRET not in raw
    assert SECRET not in repr(e)


@pytest.mark.parametrize("text,kind", [
    ("hi", "text_short"), ("x" * 80, "text_long"),
    ("https://example.com/a?b=1", "url"), ("1,234.50", "number"),
    ("a@b.com", "email_like")])
def test_text_kinds(text, kind):
    assert classify_text(text) == kind


def test_non_text_kinds_and_1mb_cap():
    pb, tok, c = setup()
    c.poll(1.0)
    big = b"a" * (2 * 1024 * 1024)
    cases = [("public.png", big, "image"),
             ("public.file-url", b"file:///x", "file"),
             ("com.foo.bar", b"zz", "other")]
    for i, (t, data, kind) in enumerate(cases):
        pb.items = {t: data}
        pb.count += 1
        ev = c.poll(2.0 + i)
        assert tok.lookup(ev[0].shape) == kind
        assert tok.lookup(ev[0].value) == hashlib.sha256(data[:1048576]).hexdigest()


def test_no_paste_and_kill_and_errors():
    from friction_engine import killswitch, paths
    pb, tok, c = setup()
    c.poll(1.0)
    pb.items = {"public.utf8-plain-text": "x"}
    pb.count += 1
    assert {e.action for e in c.poll(2.0)} == {"COPY"}
    pb.count += 1
    killswitch.kill(paths.flags_dir(), "t")
    assert c.poll(3.0) == []
    killswitch.clear(paths.flags_dir())
    bad = ClipCollector(tok, pasteboard=object(), frontmost=lambda: "x")
    assert bad.poll(1.0) == [] and bad.last_error == "clip_error"
