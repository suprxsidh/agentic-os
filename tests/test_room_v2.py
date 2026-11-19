"""Room v2 blocks B and C: project index and router validator. A fake model only."""
import json
from datetime import date

import pytest

from agentic_os import managers, meeting, room_index, room_router

T = date(2026, 11, 15)


@pytest.fixture(autouse=True)
def logdir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path_factory.mktemp("roomlog")))


class Model:
    """Fake chain. Replies come from `fn(system, user)`. Counts calls."""

    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages[0].content))
        return self.fn(system, messages[0].content)


def summarizer(system, user):
    names = [ln[3:] for ln in user.splitlines() if ln.startswith("## ")]
    return json.dumps({n: f"Summary of {n}." for n in names})


@pytest.fixture
def brain(tmp_path):
    root = tmp_path / "brain"
    (root / "projects").mkdir(parents=True)
    (root / "kai" / "managers").mkdir(parents=True)
    (root / "projects" / "alpha.md").write_text(
        "# alpha\n\n**Path:** ~/x\n\nAlpha is a tiny game about boats. It runs.\n\n"
        "## Blocked on\n- the art\n\n## Next 3 actions\n1. draw a boat\n")
    (root / "projects" / "beta.md").write_text("# beta\n\n## What it is\nBeta sorts mail.\n")
    (root / "projects" / "videosearch.md").write_text("# videosearch\nSECRET work text.\n")
    managers.seed(root, T)
    return root


def test_index_cache_hit(brain):
    m = Model(summarizer)
    lines = room_index.build_index(brain, T, m)
    assert any(ln.startswith("alpha [") and "Summary of alpha." in ln for ln in lines)
    first = len(m.calls)
    assert first >= 1
    room_index.build_index(brain, T, m)  # nothing changed: no new model call
    assert len(m.calls) == first
    assert (brain / "kai" / "index.json").exists()
    (brain / "projects" / "alpha.md").write_text("# alpha\n\nAlpha changed a lot.\n")
    room_index.build_index(brain, T, m)  # one note changed: one more call
    assert len(m.calls) == first + 1


def test_index_line_has_blocked_and_next(brain):
    line = [ln for ln in room_index.build_index(brain, T, Model(summarizer))
            if ln.startswith("alpha")][0]
    assert "blocked: the art" in line and "next: draw a boat" in line and "idle" in line


def test_index_een_excluded(brain):
    m = Model(summarizer)
    lines = room_index.build_index(brain, T, m)
    een = [ln for ln in lines if ln.startswith("videosearch")]
    assert een and "SECRET" not in een[0] and "work project" in een[0]
    assert all("SECRET" not in c[2] and "videosearch" not in c[2] for c in m.calls)


def test_index_fallback_without_model(brain):
    lines = room_index.build_index(brain, T, None)
    alpha = [ln for ln in lines if ln.startswith("alpha")][0]
    assert "Alpha is a tiny game about boats." in alpha  # first non-heading sentence

    def broken(system, user):
        raise RuntimeError("down")

    cache = room_index.refresh(brain, T, Model(broken))
    assert cache["alpha"]["source"] == "fallback"


def test_index_size_for_50_projects(tmp_path):
    root = tmp_path / "b"
    (root / "projects").mkdir(parents=True)
    (root / "kai" / "managers").mkdir(parents=True)
    for i in range(50):
        (root / "projects" / f"proj-{i}.md").write_text(
            f"# proj-{i}\n\n" + "A long sentence about the project goes here. " * 30)
    managers.seed(root, T)
    text = "\n".join(room_index.build_index(root, T, None))
    assert managers.est_tokens(text) < 3200


NAMES = {"alpha": "alpha", "beta": "beta"}


def test_validate_ok():
    reply = json.dumps([{"project": "Alpha", "kind": "answer", "text": "what is alpha?"},
                        {"project": "beta", "kind": "set_status", "text": "Stale."},
                        {"project": None, "kind": "chat", "text": "Hi."}])
    items = room_router.validate(reply, NAMES)
    assert [i["project"] for i in items] == ["alpha", "beta", None]
    assert items[1]["text"] == "stale"


def test_validate_fenced_json():
    reply = "```json\n" + json.dumps([{"project": None, "kind": "chat", "text": "Hi."}]) + "\n```"
    assert room_router.validate(reply, NAMES)[0]["kind"] == "chat"


@pytest.mark.parametrize("reply,why", [
    ("not json at all", "JSON"),
    ("[]", "non-empty"),
    (json.dumps([{"project": "gamma", "kind": "answer", "text": "q"}]), "unknown project"),
    (json.dumps([{"project": "alpha", "kind": "set_status", "text": "sleepy"}]), "status word"),
    (json.dumps([{"project": "alpha", "kind": "dance", "text": "q"}]), "bad kind"),
    (json.dumps([{"project": None, "kind": "answer", "text": "q"}]), "needs a project"),
    (json.dumps([{"project": "alpha", "kind": "new_project", "text": "q"}]), "already exists"),
])
def test_validate_rejects(reply, why):
    with pytest.raises(ValueError, match=why):
        room_router.validate(reply, NAMES)


def test_router_retries_once_then_fails_plainly(brain):
    m = Model(lambda s, u: "garbage")
    res = room_router.route(brain, "what is alpha?", m, T)
    routed = [c for c in m.calls if c[1] != room_index._SYSTEM]
    assert len(routed) == 2 and "model call failed" in res["note"]
    assert res["answers"] == {}


def test_router_many_items_all_answered(brain):
    def fn(system, user):
        if system == room_router._ROUTER_SYSTEM.format(voice=meeting.voice_lines(brain)):
            return json.dumps([
                {"project": "alpha", "kind": "answer", "text": "what is alpha?"},
                {"project": "beta", "kind": "answer", "text": "what is beta?"},
                {"project": "alpha", "kind": "set_status", "text": "blocked"},
                {"project": None, "kind": "chat", "text": "I have no notes on quill."}])
        if system == room_index._SYSTEM:
            return summarizer(system, user)
        return "An answer."

    m = Model(fn)
    res = room_router.route(brain, "q1 q2 mark alpha blocked q3", m, T)
    assert res["picked"] == ["alpha", "beta"]
    assert "1. alpha: An answer." in res["answers"]["alpha"]
    assert "3. alpha: band is now blocked" in res["answers"]["alpha"] or \
        "3. alpha: alpha: band is now blocked" in res["answers"]["alpha"]
    assert "4. I have no notes on quill." in res["note"]
    assert managers.load_manager(brain, "alpha", T).band == "blocked"
    assert res["actions"] == []  # a change that worked is told once, in the answer


def test_router_new_project_and_reorg_not_built(brain):
    def fn(system, user):
        if system == room_index._SYSTEM:
            return summarizer(system, user)
        return json.dumps([{"project": "moon-sim", "kind": "new_project", "text": "A moon sim."},
                           {"project": "alpha", "kind": "reorg", "text": "rename it"}])

    res = room_router.route(brain, "x", Model(fn), T)
    assert (brain / "projects" / "moon-sim.md").exists()
    assert (brain / "kai" / "managers" / "moon-sim.md").exists()
    assert "Not built yet" in res["answers"]["alpha"]
