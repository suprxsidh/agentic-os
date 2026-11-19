import json
import re
import subprocess
from datetime import date

import pytest

from agentic_os import managers, meeting

T = date(2026, 11, 5)


@pytest.fixture(autouse=True)
def logdir(tmp_path_factory, monkeypatch):
    d = tmp_path_factory.mktemp("roomlog")
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(d))
    monkeypatch.setenv("KAI_HUB_DIR", "")  # no hub: open uses the project folder
    return d


class Chain:
    """Fake provider chain. Routing calls get `picks`; chat calls get `answer`."""

    def __init__(self, picks=None, answer="Short answer.", fail=False, route_text=None, many_text=None):
        self.calls, self.picks, self.answer, self.fail = [], picks or [], answer, fail
        self.route_text, self.many_text = route_text, many_text

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages))
        if self.fail:
            from agentic_os.providers import ProviderError
            raise ProviderError("down")
        if system == meeting._MANY_SYSTEM:
            if self.many_text is not None:
                return self.many_text
            names = re.findall(r"^## (\S+)", messages[0].content, re.M)
            return json.dumps({n: self.answer for n in names})
        return self.answer

    def chat_calls(self):
        return list(self.calls)


def _brain(tmp_path, names, **kw):
    (tmp_path / "projects").mkdir(parents=True, exist_ok=True)
    for n in names:
        (tmp_path / "projects" / f"{n}.md").write_text(f"# {n}\nnote for {n}\n")
        managers.save_manager(tmp_path, managers.Manager(n, last_contact=T, **kw))
    return tmp_path


def test_everyone_with_een_seated_gets_fixed_text_and_no_model_call(tmp_path):
    root = _brain(tmp_path, ["eagle-eye-networks", "kai"])
    managers.add_deadline(root, "eagle-eye-networks", date(2026, 11, 20), "ship")
    chain = Chain()
    out = meeting.broadcast(root, "status?", chain, T)
    assert "work project" in out["eagle-eye-networks"] and "2026-11-20 ship" in out["eagle-eye-networks"]
    assert len(chain.chat_calls()) == 1  # kai only
    assert all("eagle" not in str(c[2][0].content).lower() for c in chain.calls)


def test_everyone_with_43_managers_seats_six_and_only_they_call_a_model(tmp_path):
    root = _brain(tmp_path, [f"proj{i:02d}" for i in range(43)])
    chain = Chain()
    out = meeting.broadcast(root, "ideas?", chain, T)
    assert len(out) == 6 and len(chain.calls) == 1  # one batched call for all six
    called = [m.project for m in managers.list_managers(root, T)]
    assert len(meeting.seat(root, T, called, [])) == 6


def test_live_cap_hit_broadcast_everyone_says_out_of_budget(tmp_path, monkeypatch):
    root = _brain(tmp_path, ["a", "b", "c"])
    monkeypatch.setattr(meeting, "LIVE_DAILY_CAP", 50)
    chain = Chain()
    out = meeting.broadcast(root, "ideas?", chain, T)
    assert out == {p: meeting.OUT_OF_BUDGET for p in "abc"}
    assert len(chain.calls) == 0 and managers.load_live(root, T) == 0


def test_say_many_reserves_then_settles_within_cap(tmp_path, monkeypatch):
    root = _brain(tmp_path, ["a", "b"])
    probe = Chain()
    meeting.say_many(root, ["a", "b"], "ideas?", probe, T)
    _t, system, msgs = probe.calls[0]
    need = managers.est_tokens(system) + managers.est_tokens(msgs[0].content) + meeting.many_reserve(2)
    (root / "kai" / "managers" / "usage.md").unlink()
    monkeypatch.setattr(meeting, "LIVE_DAILY_CAP", need)  # room for exactly one batch
    out = meeting.say_many(root, ["a", "b"], "ideas?", Chain(), T)
    assert out == {"a": "Short answer.", "b": "Short answer."}
    assert managers.load_live(root, T) <= need
    again = meeting.say_many(root, ["a", "b"], "ideas?", Chain(), T)
    assert again == {"a": meeting.OUT_OF_BUDGET, "b": meeting.OUT_OF_BUDGET}


def test_say_many_one_call_een_fixed_and_never_in_prompt(tmp_path):
    root = _brain(tmp_path, ["eagle-eye-networks", "kai", "a"])
    chain = Chain()
    out = meeting.say_many(root, ["eagle-eye-networks", "kai", "a"], "status?", chain, T)
    assert "work project" in out["eagle-eye-networks"] and out["kai"] == out["a"] == "Short answer."
    assert len(chain.calls) == 1
    assert "eagle" not in (chain.calls[0][1] + chain.calls[0][2][0].content).lower()


def test_say_many_only_een_makes_no_call(tmp_path):
    root = _brain(tmp_path, ["eagle-eye-networks"])
    chain = Chain()
    out = meeting.say_many(root, ["eagle-eye-networks"], "hi", chain, T)
    assert "work project" in out["eagle-eye-networks"] and chain.calls == []


def test_say_many_bad_json_retries_once_then_no_answer_line(tmp_path):
    root = _brain(tmp_path, ["a", "b"])
    chain = Chain(many_text="sorry, no json here")
    out = meeting.say_many(root, ["a", "b"], "hi", chain, T)
    assert out == {"a": meeting.NO_ANSWER_LINE, "b": meeting.NO_ANSWER_LINE}
    assert meeting.NO_ANSWER_LINE == "No answer came back from the model. Ask again."
    assert len(chain.calls) == 2


def test_say_many_provider_failure_is_not_retried(tmp_path):
    class Down:
        def __init__(self):
            self.calls, self.failures = 0, []

        def complete(self, tier, system, messages):
            self.calls += 1
            self.failures = [("gemini", "HTTP 503: busy")]
            raise RuntimeError("down")

    root = _brain(tmp_path, ["a", "b"])
    chain = Down()
    out = meeting.say_many(root, ["a", "b"], "hi", chain, T)
    assert out == {"a": meeting.NO_ANSWER_LINE, "b": meeting.NO_ANSWER_LINE}
    assert chain.calls == 1


def test_say_many_missing_key_retries_only_missing_once(tmp_path):
    root = _brain(tmp_path, ["a", "b"])

    class C(Chain):
        def complete(self, tier, system, messages):
            self.calls.append((tier, system, messages))
            return json.dumps({"a": "A line"}) if len(self.calls) == 1 else json.dumps({"b": "B line"})
    chain = C()
    out = meeting.say_many(root, ["a", "b"], "hi", chain, T)
    assert out == {"a": "A line", "b": "B line"}
    assert len(chain.calls) == 2
    retry = chain.calls[1][2][0].content
    assert "## b" in retry and "## a" not in retry


def test_say_many_all_keys_makes_one_call(tmp_path):
    root = _brain(tmp_path, ["a", "b"])
    chain = Chain()
    meeting.say_many(root, ["a", "b"], "hi", chain, T)
    assert len(chain.calls) == 1


def test_say_many_keys_match_case_and_emoji(tmp_path):
    root = _brain(tmp_path, ["Laziness"])
    chain = Chain(many_text=json.dumps({"😴 laziness": "Parked."}))
    out = meeting.say_many(root, ["Laziness"], "hi", chain, T)
    assert out == {"Laziness": "Parked."} and len(chain.calls) == 1


def test_say_many_missing_key_gets_fallback_others_kept_and_lines_capped(tmp_path):
    root = _brain(tmp_path, ["a", "b"])
    chain = Chain(many_text=json.dumps({"a": "x\n" + "word " * 200}))
    out = meeting.say_many(root, ["a", "b"], "hi", chain, T)
    assert "\n" not in out["a"] and 0 < len(out["a"]) <= meeting.MAX_REPLY_CHARS
    assert out["b"] == meeting.NO_ANSWER_LINE


def test_say_many_provider_failure_gives_back_reserve(tmp_path):
    root = _brain(tmp_path, ["a", "b"])
    out = meeting.say_many(root, ["a", "b"], "hi", Chain(fail=True), T)
    assert out == {"a": meeting.NO_ANSWER_LINE, "b": meeting.NO_ANSWER_LINE}
    assert managers.load_live(root, T) == 0


def test_say_many_unknown_project_raises(tmp_path):
    import pytest
    root = _brain(tmp_path, ["a"])
    with pytest.raises(ValueError):
        meeting.say_many(root, ["a", "ghost"], "hi", Chain(), T)


def test_seat_asking_first_oldest_first_then_called_then_picked_max_six(tmp_path):
    root = _brain(tmp_path, ["a", "b", "c", "d", "e", "f", "g", "h"])
    for n, d in (("g", date(2026, 11, 1)), ("h", date(2026, 10, 1))):
        m = managers.load_manager(root, n, T)
        m.ask, m.ask_since = "tonight?", d
        managers.save_manager(root, m)
    assert meeting.seat(root, T, ["a", "b"], ["c", "ghost", "d", "e", "f"]) == ["h", "g", "a", "b", "c", "d"]
    assert meeting.seat(root, T, ["a"], ["a", "h"]) == ["h", "g", "a"]


def test_seat_skips_hard_completed(tmp_path):
    root = _brain(tmp_path, ["a"])
    managers.save_manager(root, managers.Manager("done", "hard_completed", last_contact=T))
    assert meeting.seat(root, T, ["done", "a"], []) == ["a"]


def test_add_usage_two_threads_total_is_exact(tmp_path):
    import threading
    def work():
        for _ in range(1000):
            managers.add_usage(tmp_path, T, 1, 0, live=1)
    ts = [threading.Thread(target=work) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert managers.load_live(tmp_path, T) == 2000
    assert managers.load_usage(tmp_path, T)[0] == 2000
    assert (tmp_path / "kai" / "managers" / "usage.md.lock").exists()


def test_concurrent_calls_cannot_both_pass_the_cap(tmp_path, monkeypatch):
    import threading
    root = _brain(tmp_path, ["a"])
    monkeypatch.setattr(meeting, "LIVE_DAILY_CAP", 1000)
    managers.add_usage(root, T, 0, 0, live=1000 - 400)  # room for one call only
    gate = threading.Barrier(2)

    class Slow(Chain):
        def complete(self, tier, system, messages):
            try:
                gate.wait(timeout=0.5)  # both calls would be in flight if both passed
            except threading.BrokenBarrierError:
                pass
            return super().complete(tier, system, messages)

    chain, results = Slow(), []
    def go():
        results.append(meeting._complete(root, chain, "s" * 40, "u" * 40, T))
    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(r is None for r in results) == [False, True]
    assert len(chain.calls) == 1


def test_failed_provider_call_gives_back_the_reserve(tmp_path):
    root = _brain(tmp_path, ["a"])
    assert meeting._complete(root, Chain(fail=True), "s", "u", T) == ""
    assert managers.load_live(root, T) == 0


def test_ask_since_roundtrip_and_old_files_load_none(tmp_path):
    root = _brain(tmp_path, ["a"])
    assert managers.load_manager(root, "a", T).ask_since is None
    m = managers.load_manager(root, "a", T)
    m.ask, m.ask_since = "q", date(2026, 11, 2)
    managers.save_manager(root, m)
    assert "ask_since: 2026-11-02" in (root / "kai/managers/a.md").read_text()
    assert managers.load_manager(root, "a", T).ask_since == date(2026, 11, 2)


def test_set_ask_stamps_today_and_clear_ask_removes_it(tmp_path):
    root = _brain(tmp_path, ["a"])
    managers.set_ask(root, "a", "tonight?")
    assert managers.load_manager(root, "a", T).ask_since == date.today()
    managers.clear_ask(root, "a")
    m = managers.load_manager(root, "a", T)
    assert m.ask == "" and m.ask_since is None


def test_seat_sorts_asking_by_ask_since_none_last_then_name(tmp_path):
    root = _brain(tmp_path, ["a", "b", "c", "d"])
    for n, since in (("a", None), ("b", date(2026, 11, 3)), ("c", date(2026, 11, 1)), ("d", date(2026, 11, 3))):
        m = managers.load_manager(root, n, T)
        m.ask, m.ask_since = "q", since
        managers.save_manager(root, m)
    assert meeting.seat(root, T, [], []) == ["c", "b", "d", "a"]


# --- digest (perf: cheaper chat) ---------------------------------------------

def _note(tmp_path, name, body):
    (tmp_path / "projects").mkdir(parents=True, exist_ok=True)
    (tmp_path / "projects" / f"{name}.md").write_text(body)


def test_digest_structured_note_takes_state_blocked_next_in_order(tmp_path):
    _note(tmp_path, "a", "# a\n\nintro junk\n\n## Current state (checked today)\n\n- built the engine\n- tests green\n"
          "- third point\n- fourth point\n\n## Other\nNext 3 mentioned late\n"
          "Blocked on: the API key. Next 3: ship, test, write docs.\n")
    d = managers.digest(tmp_path, "a")
    assert len(d) <= 800 and d.startswith("What: a\n")
    assert d.index("built the engine") < d.index("third point") < d.index("Blocked on: the API key")
    assert d.index("Blocked on") < d.index("Next 3: ship")
    assert "fourth point" not in d and "intro junk" not in d
    assert "Next 3: ship, test, write docs." in d


def test_digest_unstructured_note_uses_first_800_chars_after_title(tmp_path):
    _note(tmp_path, "b", "# b\n" + "x" * 2000)
    d = managers.digest(tmp_path, "b")
    assert d == ("What: b\n" + "x" * 2000)[:800]


def test_digest_what_line_from_h1(tmp_path):
    _note(tmp_path, "lz", "# 😴 Laziness — Auto Skip Chrome extension\n\n## Current state\n- parked\n")
    assert managers.digest(tmp_path, "lz").splitlines()[0] == "What: 😴 Laziness — Auto Skip Chrome extension"
    _note(tmp_path, "long", "# " + "w" * 300 + "\n## Current state\n- x\n")
    assert managers.digest(tmp_path, "long").splitlines()[0] == "What: " + "w" * 120
    _note(tmp_path, "noh", "no heading here\n")
    assert managers.digest(tmp_path, "noh") == "no heading here"


def test_digest_missing_or_bad_file_gives_empty_string(tmp_path):
    assert managers.digest(tmp_path, "nope") == ""
    assert managers.digest(tmp_path, "../x") == ""


# --- routing prefilter ---------------------------------------------------------


# --- measurement ----------------------------------------------------------------

def test_reply_cap_is_600_and_batch_reserve_scales_per_project():
    assert meeting.MAX_REPLY_CHARS == 600
    assert meeting.many_reserve(1) == 100 and meeting.many_reserve(6) == 400


def _prompt_tokens(call):
    return managers.est_tokens(call[1]) + managers.est_tokens(call[2][0].content)


def _job(status="finished"):
    from agentic_os import builds
    return builds.Job(id="j1", project="alpha", request="add dark mode", status=status,
                      model="sonnet", cap_usd=5)


# ---- slice 1: chat memory, intent split, router, voice -------------------------
def _turn(logdir, user, picked, reply="ok", minutes_ago=1, project=None):
    from datetime import datetime, timedelta
    t = (datetime.now() - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
    rec = {"t": t, "project": project, "user": user, "error": None,
           "reply": json.dumps({"picked": picked, "answers": {p: reply for p in picked}, "note": ""})}
    with open(logdir / f"{date.today().isoformat()}.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


def _about(root, name, text):
    d = root / "kai" / "about"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text(f"# {name}\n{text}\n")


def _last_user(chain, system):
    return [c for c in chain.calls if c[1] == system][-1][2][0].content


def test_memory_only_recent_turns_max_six_and_old_ones_dropped(tmp_path, logdir):
    root = _brain(tmp_path, ["deck"])
    _turn(logdir, "ancient question", ["deck"], minutes_ago=45)
    for i in range(8):
        _turn(logdir, f"q{i}", ["deck"], minutes_ago=10 - i)
    turns = meeting.recent_turns(root)
    assert [t["user"] for t in turns] == [f"q{i}" for i in range(2, 8)]


def test_memory_never_carries_work_project_turns(tmp_path, logdir):
    root = _brain(tmp_path, ["eagle-eye-networks", "deck"])
    _turn(logdir, "tell me about eagle-eye-networks", ["eagle-eye-networks"], reply="secret work text")
    _turn(logdir, "hello", ["deck"], reply="eagle-eye-networks is a work project. I do not discuss it here.")
    _turn(logdir, "fine one", ["deck"])
    assert [t["user"] for t in meeting.recent_turns(root)] == ["fine one"]
    chain = Chain()
    meeting.kai_route(root, "what is deck", chain, T)
    assert "secret work text" not in str([c[2][0].content for c in chain.calls])


def test_memory_stale_focus_is_ignored_after_30_minutes(tmp_path, logdir):
    root = _brain(tmp_path, ["deck", "alpha"])
    _turn(logdir, "deck", ["deck"], minutes_ago=40)
    assert meeting.recent_turns(root) == []


# ---- walk-through ------------------------------------------------------------

def _walk_brain(tmp_path):
    import os
    import time

    root = _brain(tmp_path, ["old", "mid", "new", "act1", "eagle-eye-networks"])
    for n, band, days in [("old", "stale", 300), ("mid", "stale", 100), ("new", "stale", 40),
                          ("act1", "active", 5), ("eagle-eye-networks", "stale", 500)]:
        m = managers.load_manager(root, n, T)
        m.band = band
        managers.save_manager(root, m)
        ts = time.time() - days * 86400
        os.utime(root / "projects" / f"{n}.md", (ts, ts))
    (root / "kai" / "about").mkdir(parents=True, exist_ok=True)
    (root / "kai" / "about" / "old.md").write_text("Old is a deck maker. It does slides.\n")
    return root


GO = "go through all my projects and ask me the state of each"


