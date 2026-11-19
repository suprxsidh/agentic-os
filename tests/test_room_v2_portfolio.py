"""Room v2 block G: tags in the index and the portfolio router kind. A fake model only."""
import json
from datetime import date

import pytest

from agentic_os import managers, meeting, room_index, room_router

T = date(2026, 11, 15)
ROUTER = lambda b: room_router._ROUTER_SYSTEM.format(voice=meeting.voice_lines(b))  # noqa: E731


@pytest.fixture(autouse=True)
def logdir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path_factory.mktemp("roomlog")))


class Model:
    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages[0].content))
        return self.fn(system, messages[0].content)


def tagger(system, user):
    names = [ln[3:] for ln in user.splitlines() if ln.startswith("## ")]
    return json.dumps({n: {"summary": f"Summary of {n}.", "tags": ["Game", "vibecoded"]}
                       for n in names})


@pytest.fixture
def brain(tmp_path):
    root = tmp_path / "brain"
    (root / "projects").mkdir(parents=True)
    (root / "kai" / "managers").mkdir(parents=True)
    (root / "projects" / "alpha.md").write_text("# alpha\n\nA boat game.\n")
    (root / "projects" / "beta.md").write_text("# beta\n\nSorts mail.\n")
    (root / "projects" / "videosearch.md").write_text("# videosearch\nSECRET work text.\n")
    managers.seed(root, T)
    return root


def test_tags_stored_and_in_line(brain):
    m = Model(tagger)
    lines = room_index.build_index(brain, T, m)
    cache = json.loads((brain / "kai" / "index.json").read_text())
    assert cache["alpha"]["tags"] == ["game", "vibecoded"]
    assert cache["alpha"]["v"] == room_index.VERSION
    assert "tags: game, vibecoded" in [ln for ln in lines if ln.startswith("alpha")][0]


def test_old_version_rebuilds(brain):
    m = Model(tagger)
    room_index.build_index(brain, T, m)
    n = len(m.calls)
    room_index.build_index(brain, T, m)
    assert len(m.calls) == n  # same version: cache hit
    cache = json.loads((brain / "kai" / "index.json").read_text())
    for e in cache.values():
        e["v"] = room_index.VERSION - 1  # an old entry
    (brain / "kai" / "index.json").write_text(json.dumps(cache))
    room_index.build_index(brain, T, m)
    assert len(m.calls) == n + 1  # rebuilt
    assert json.loads((brain / "kai" / "index.json").read_text())["beta"]["v"] == room_index.VERSION


def test_een_has_no_tags_and_no_text_sent(brain):
    m = Model(tagger)
    lines = room_index.build_index(brain, T, m)
    cache = json.loads((brain / "kai" / "index.json").read_text())
    assert "videosearch" not in cache
    een = [ln for ln in lines if ln.startswith("videosearch")][0]
    assert "tags" not in een and "SECRET" not in een
    assert all("videosearch" not in c[2] and "SECRET" not in c[2] for c in m.calls)


def _router_fn(brain, first, second=None):
    def fn(system, user):
        if system == room_index._SYSTEM:
            return tagger(system, user)
        if system == ROUTER(brain):
            return json.dumps(second if second is not None and "Notes you asked for" in user else first)
        raise AssertionError("unexpected call")
    return fn


def test_portfolio_validation_drops_unknown_and_een():
    names = {"alpha": "alpha", "beta": "beta", "videosearch": "videosearch"}
    reply = json.dumps([{"project": None, "kind": "portfolio", "text": "Two games.", "list": [
        {"project": "alpha", "reason": "a boat game", "borderline": ""},
        {"project": "ghost", "reason": "not a project"},
        {"project": "videosearch", "reason": "work"},
        {"project": "beta", "reason": "sorts mail", "borderline": "maybe a tool"}]}])
    it = room_router.validate(reply, names, {"videosearch"})[0]
    assert [e["project"] for e in it["list"]] == ["alpha", "beta"]
    assert it["list"][1]["borderline"] == "maybe a tool"


def test_portfolio_listed_project_needs_reason():
    reply = json.dumps([{"project": None, "kind": "portfolio", "text": "One.",
                         "list": [{"project": "alpha", "reason": ""}]}])
    with pytest.raises(ValueError, match="no reason"):
        room_router.validate(reply, {"alpha": "alpha"})


def test_portfolio_end_to_end_text(brain):
    first = [{"project": None, "kind": "portfolio", "text": "Found 2.", "list": [
        {"project": "alpha", "reason": "a boat game", "borderline": ""},
        {"project": "beta", "reason": "sorts mail", "borderline": "more a tool than a game"},
        {"project": "videosearch", "reason": "work thing"}]}]
    m = Model(_router_fn(brain, first))
    res = room_router.route(brain, "which are games?", m, T)
    assert "- alpha: a boat game." in res["note"]
    assert "- beta (borderline: more a tool than a game): sorts mail." in res["note"]
    assert "videosearch" not in res["note"]
    assert len(m.calls) == 2  # one index call, one router call


def test_portfolio_reply_cap_is_2500(brain):
    rows = [{"project": "alpha", "reason": "x" * 200, "borderline": ""}]
    it = {"kind": "portfolio", "text": "Lead.", "list": rows * 40, "project": None}
    assert len(room_router.portfolio_text(it)) <= room_router.PORTFOLIO_MAX_CHARS
    chat = room_router.run_item(brain, {"kind": "chat", "project": None, "text": "word " * 600},
                                None, T, "")[0]
    assert len(chat) <= room_router.CHAT_MAX_CHARS


def test_need_detail_runs_once(brain):
    ask = [{"project": None, "kind": "portfolio", "text": "", "list": [],
            "need_detail": ["beta", "videosearch", "ghost"]}]
    again = [{"project": None, "kind": "portfolio", "text": "Done.", "need_detail": ["alpha"],
              "list": [{"project": "beta", "reason": "sorts mail"}]}]
    m = Model(_router_fn(brain, ask, again))
    res = room_router.route(brain, "which are utilities?", m, T)
    routed = [c for c in m.calls if c[1] == ROUTER(brain)]
    assert len(routed) == 2  # the first call and exactly one more
    assert "Sorts mail" in routed[1][2]  # beta's note head was sent
    assert "SECRET" not in routed[1][2] and "videosearch" not in routed[1][2].split("Notes you asked for")[1]
    assert "- beta: sorts mail." in res["note"]
    assert "alpha" not in res["note"]  # the second ask was ignored


def test_deadline_in_index_line(brain):
    managers.add_deadline(brain, "alpha", date(2026, 11, 17), "ship the smoke test")
    lines = room_index.build_index(brain, T, Model(tagger))
    alpha = [ln for ln in lines if ln.startswith("alpha")][0]
    assert "due 2026-11-17 (2d left): ship the smoke test" in alpha
    assert "due" not in [ln for ln in lines if ln.startswith("beta")][0]


def test_validator_accepts_chat_for_intent_message():
    reply = json.dumps([{"project": None, "kind": "chat",
                         "text": "alpha is due in 2 days. You said instead of anything else."}])
    it = room_router.validate(reply, {"alpha": "alpha"})[0]
    assert it["kind"] == "chat" and it["project"] is None


def test_done_with_open_work_says_it_and_offers_undo(brain):
    first = [{"project": "alpha", "kind": "set_status", "text": "done",
              "open_work": "3 commits are not pushed"}]
    res = room_router.route(brain, "mark alpha done", Model(_router_fn(brain, first)), T)
    text = " ".join(res["answers"].values()) + res["note"]
    assert "band is now completed" in text
    assert "Still open per your notes: 3 commits are not pushed." in text
    assert "undo" in text.lower()
    assert managers.load_manager(brain, "alpha", T).band == "completed"


def test_work_project_named_gets_fixed_line_even_without_a_note(tmp_path):
    root = tmp_path / "b"
    (root / "projects").mkdir(parents=True)
    (root / "kai" / "managers").mkdir(parents=True)
    m = Model(lambda s, u: "x")
    res = room_router.route(root, "how is videosearch going?", m, T)
    assert m.calls == []  # no model call, no text sent
    assert "work project" in res["note"] and "stay out" in res["note"]
    assert "no notes" not in res["note"].lower() and "set it up" not in res["note"].lower()


def test_index_line_has_newest_entry_date(brain):
    (brain / "projects" / "alpha.md").write_text("# alpha\n\nA boat game.\n- 2026-10-01 started\n- 2026-11-02 signed off\n")
    line = [ln for ln in room_index.build_index(brain, T, Model(tagger)) if ln.startswith("alpha")][0]
    assert "newest entry 2026-11-02" in line
