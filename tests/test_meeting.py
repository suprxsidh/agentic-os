import json
import re
import subprocess
from datetime import date

import pytest

from agentic_os import managers, meeting

T = date(2026, 11, 5)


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
        if system == meeting._ROUTE_SYSTEM:
            return self.route_text if self.route_text is not None else \
                json.dumps({"picked": self.picks, "note": "Which one?"})
        if system == meeting._MANY_SYSTEM:
            if self.many_text is not None:
                return self.many_text
            names = re.findall(r"^## (\S+)", messages[0].content, re.M)
            return json.dumps({n: self.answer for n in names})
        return self.answer

    def chat_calls(self):
        return [c for c in self.calls if c[1] != meeting._ROUTE_SYSTEM]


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


def test_chat_and_many_prompts_deny_powers():
    for s in (meeting._CHAT_SYSTEM, meeting._MANY_SYSTEM):
        assert "You cannot change, close, build or schedule anything" in s
        assert "Never say you did" in s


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


def test_kai_finds_no_fit_says_so_and_seats_none(tmp_path):
    root = _brain(tmp_path, ["a", "b"], ask="tonight?")
    chain = Chain(picks=[])
    r = meeting.kai_route(root, "any games to polish?", chain, T)
    assert r["picked"] == [] and r["answers"] == {} and r["ranked"] == []
    assert r["note"]
    assert len(chain.calls) == 1  # the routing call only, nobody answered


def test_kai_picks_fitting_managers_in_order_and_ignores_unknown(tmp_path):
    root = _brain(tmp_path, ["a", "b", "c"])
    r = meeting.kai_route(root, "party", Chain(picks=["c", "ghost", "a"]), T)
    assert r["picked"] == ["c", "a"] and list(r["answers"]) == ["c", "a"] and r["ranked"] == ["c", "a"]


def test_kai_never_sends_een_to_model(tmp_path):
    root = _brain(tmp_path, ["eagle-eye-networks", "kai"])
    chain = Chain(picks=["eagle-eye-networks", "kai"])
    r = meeting.kai_route(root, "x", chain, T)
    assert r["picked"] == ["kai"]
    assert all("eagle" not in str(c[2][0].content).lower() for c in chain.calls)


def test_provider_failure_gives_fixed_line_not_blank(tmp_path):
    root = _brain(tmp_path, ["a"])
    out = meeting.say(root, "a", "hi", Chain(fail=True), T)
    assert out == meeting.FALLBACK_LINE
    assert managers.load_live(root, T) == 0


def test_empty_reply_gives_fixed_line_not_blank(tmp_path):
    root = _brain(tmp_path, ["a"])
    assert meeting.say(root, "a", "hi", Chain(answer="  \n "), T) == meeting.FALLBACK_LINE
    assert meeting.say(root, "a", "hi", Chain(answer=None), T) == meeting.FALLBACK_LINE


def test_kai_route_provider_failure_has_note_and_seats_none(tmp_path):
    root = _brain(tmp_path, ["a"])
    r = meeting.kai_route(root, "x", Chain(fail=True), T)
    assert r["picked"] == [] and r["note"] == meeting.ROUTE_FAIL_NOTE


def test_kai_route_falls_back_to_names_in_plain_text(tmp_path):
    root = _brain(tmp_path, ["alpha", "beta"])
    r = meeting.kai_route(root, "x", Chain(route_text="Try beta, then alpha."), T)
    assert r["picked"] == ["beta", "alpha"]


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


def test_prompt_holds_file_note_plan_head_and_personality(tmp_path):
    folder = tmp_path / "code" / "a"
    folder.mkdir(parents=True)
    (folder / "BUILD_PLAN.md").write_text("\n".join(f"plan line {i}" for i in range(1, 60)))
    root = tmp_path / "brain"
    (root / "projects").mkdir(parents=True)
    (root / "projects" / "a.md").write_text(f"# a\n\n**Path:** {folder}\nbrain note text\n")
    managers.save_manager(root, managers.Manager("a", personality="dry and blunt", last_contact=T))
    chain = Chain()
    meeting.say(root, "a", "hello", chain, T)
    _tier, system, msgs = chain.calls[0]
    user = msgs[0].content
    assert "dry and blunt" in system
    assert "band: active" in user and "brain note text" in user
    assert "plan line 15" in user and "plan line 16" not in user and "hello" in user


def test_say_caps_plan_head_chars_and_uses_digest_not_whole_note(tmp_path):
    folder = tmp_path / "code" / "a"
    folder.mkdir(parents=True)
    (folder / "BUILD_PLAN.md").write_text("\n".join("p" * 300 for _ in range(10)))
    root = tmp_path / "brain"
    (root / "projects").mkdir(parents=True)
    (root / "projects" / "a.md").write_text(f"# a\n\n**Path:** {folder}\n" + "n" * 3000)
    managers.save_manager(root, managers.Manager("a", last_contact=T))
    chain = Chain()
    meeting.say(root, "a", "hello", chain, T)
    user = chain.calls[0][2][0].content
    assert user.count("p" * 300) <= 5 and user.count("n") <= 800 + 20


def test_live_usage_is_separate_and_old_lines_still_parse(tmp_path):
    root = _brain(tmp_path, ["a"])
    d = managers.managers_dir(root)
    (d / "usage.md").write_text("# old\n2026-11-04 tokens=500 reminders=2\n2026-11-05 tokens=7 reminders=1\n")
    assert managers.load_usage(root, T) == (7, 1) and managers.load_live(root, T) == 0
    meeting.say(root, "a", "hi", Chain(), T)
    assert managers.load_usage(root, T) == (7, 1) and managers.load_live(root, T) > 0
    assert "2026-11-04 tokens=500 reminders=2 live=0" in (d / "usage.md").read_text()
    managers.add_usage(root, T, 10, 0)
    assert managers.load_live(root, T) > 0  # reminder writes keep the live count


def test_say_unknown_project_raises(tmp_path):
    import pytest
    root = _brain(tmp_path, ["a"])
    with pytest.raises(ValueError):
        meeting.say(root, "ghost", "hi", Chain(), T)
    with pytest.raises(ValueError):
        meeting.say(root, "../x", "hi", Chain(), T)


def test_reply_with_newlines_is_one_capped_line(tmp_path):
    root = _brain(tmp_path, ["a"])
    out = meeting.say(root, "a", "hi", Chain(answer="x\n" + "word " * 200), T)
    assert "\n" not in out and len(out) <= meeting.MAX_REPLY_CHARS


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

def test_candidates_score_by_word_overlap_and_skip_een_and_closed(tmp_path):
    root = _brain(tmp_path, ["eagle-eye-networks", "guitar-app", "outlier", "other"])
    _note(root, "outlier", "# outlier\n## Current state\n- stock screener for dividends\n")
    managers.save_manager(root, managers.Manager("done-guitar", "hard_completed", last_contact=T))
    got = meeting.candidates(root, "any guitar ideas, or a dividends screener?", T)
    assert got[:2] in (["guitar-app", "outlier"], ["outlier", "guitar-app"])
    assert "eagle-eye-networks" not in got and "done-guitar" not in got and "other" not in got


def test_candidates_ask_boost_breaks_a_tie(tmp_path):
    root = _brain(tmp_path, ["alpha-game", "beta-game"])
    managers.set_ask(root, "beta-game", "tonight?")
    assert meeting.candidates(root, "game", T)[0] == "beta-game"


def test_candidates_no_overlap_falls_back_to_most_recent_ten(tmp_path):
    root = _brain(tmp_path, [f"p{i:02d}" for i in range(15)])
    for i in range(15):
        m = managers.load_manager(root, f"p{i:02d}", T)
        m.last_contact = date(2026, 10, 1 + i)
        managers.save_manager(root, m)
    got = meeting.candidates(root, "zzzz qqqq", T)
    assert len(got) == 10 and got[0] == "p14" and "p04" not in got and "p05" in got


def test_kai_route_sends_only_candidates_one_line_each(tmp_path):
    root = _brain(tmp_path, [f"proj{i:02d}" for i in range(30)] + ["guitar-app"])
    chain = Chain(picks=["guitar-app"])
    r = meeting.kai_route(root, "guitar tonight", chain, T)
    assert r["picked"] == ["guitar-app"]
    route = [c for c in chain.calls if c[1] == meeting._ROUTE_SYSTEM][0][2][0].content
    assert "guitar-app [active]" in route and route.count("\n- ") <= 10
    assert "proj05" not in route


# --- measurement ----------------------------------------------------------------

def test_reply_cap_is_600_and_batch_reserve_scales_per_project():
    assert meeting.MAX_REPLY_CHARS == 600
    assert meeting.many_reserve(1) == 100 and meeting.many_reserve(6) == 400


def _prompt_tokens(call):
    return managers.est_tokens(call[1]) + managers.est_tokens(call[2][0].content)


def test_measure_prompt_sizes_with_48_managers_and_six_big_notes(tmp_path, capsys):
    root = tmp_path
    (root / "projects").mkdir()
    big = [f"big{i}" for i in range(6)]
    body = ("## Current state\n- " + "state " * 100 + "\n\nBlocked on: " + "block " * 20 +
            "\nNext 3: " + "step " * 30 + "\n")
    for n in big + [f"small{i:02d}" for i in range(42)]:
        text = f"# {n}\n" + (body + "filler " * 400)[:3000] if n in big else f"# {n}\nshort note\n"
        (root / "projects" / f"{n}.md").write_text(text)
        managers.save_manager(root, managers.Manager(
            n, personality="dry, blunt and short", last_contact=T,
            ask="tonight?" if n in big else ""))
    chain = Chain()
    meeting.broadcast(root, "what is the state of things?", chain, T)
    a = _prompt_tokens(chain.calls[0])
    chain = Chain(picks=big)
    r = meeting.kai_route(root, "zzzz qqqq", chain, T)
    route_call = [c for c in chain.calls if c[1] == meeting._ROUTE_SYSTEM][0]
    b = _prompt_tokens(route_call)
    reply_route = json.dumps({"picked": big, "note": "Which one?"})
    reply_many = json.dumps({n: chain.answer for n in big})
    total = sum(_prompt_tokens(c) + managers.est_tokens(
        reply_route if c[1] == meeting._ROUTE_SYSTEM else reply_many) for c in chain.calls)
    with capsys.disabled():
        print(f"\nMEASURE fixture: broadcast prompt={a} routing prompt={b} full Kai question={total} est tokens")
    assert len(r["answers"]) == 6
    assert a < 1500 and b < 1000 and total < 3000


def _job(status="finished"):
    from agentic_os import builds
    return builds.Job(id="j1", project="alpha", request="add dark mode", status=status,
                      model="sonnet", cap_usd=5)


def test_say_done_applies_reply_without_model(tmp_path):
    root = _brain(tmp_path, ["alpha"])
    chain = Chain()
    out = meeting.say(root, "alpha", " Done ", chain, T)
    assert "completed" in out and chain.calls == []
    assert managers.load_manager(root, "alpha", T).band == "completed"


def test_say_done_with_open_job_returns_text_not_crash(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, ["alpha"])
    monkeypatch.setattr(builds, "open_jobs", lambda r, p: [_job()])
    chain = Chain()
    out = meeting.say(root, "alpha", "done", chain, T)
    assert "build job" in out and chain.calls == []
    assert managers.load_manager(root, "alpha", T).band != "completed"


def test_say_ready_calls_mark_ready_no_model(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, ["alpha"])
    monkeypatch.setattr(builds, "mark_ready", lambda r, p: f"{p} marked ready")
    chain = Chain()
    assert meeting.say(root, "alpha", "ready", chain, T) == "alpha marked ready"
    assert chain.calls == []


def test_say_build_reply_starts_job(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, ["alpha"])
    seen = []

    def fake(r, p, request, model, now, **kw):
        seen.append((p, request, model, now))
        j = _job()
        j.model, j.cap_usd = model, 10
        return j

    monkeypatch.setattr(builds, "start_job", fake)
    out = meeting.say(root, "alpha", "please add dark mode", Chain(answer="BUILD opus: add dark mode"), T)
    assert len(seen) == 1 and seen[0][:3] == ("alpha", "add dark mode", "opus")
    assert "add dark mode" in out and "opus" in out and "$" in out


def test_say_build_refusal_comes_back_as_text(tmp_path, monkeypatch):
    from agentic_os import builds

    def boom(*a, **k):
        raise RuntimeError("alpha already has an open build job")

    monkeypatch.setattr(builds, "start_job", boom)
    out = meeting.say(_brain(tmp_path, ["alpha"]), "alpha", "build it", Chain(answer="BUILD: x"), T)
    assert out == "alpha already has an open build job"


def test_chat_system_mentions_build():
    assert "BUILD:" in meeting._CHAT_SYSTEM and "BUILD opus:" in meeting._CHAT_SYSTEM


@pytest.mark.parametrize("exc,expect", [
    (subprocess.CalledProcessError(1, "git", stderr="fatal: bad ref\nmore"), "fatal: bad ref"),
    (subprocess.CalledProcessError(1, "git", stderr=""), "could not create the build branch"),
    (OSError("disk"), "disk"),
])
def test_say_build_start_errors_are_text(tmp_path, monkeypatch, exc, expect):
    from agentic_os import builds

    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(builds, "start_job", boom)
    out = meeting.say(_brain(tmp_path, ["alpha"]), "alpha", "build it", Chain(answer="BUILD: x"), T)
    assert isinstance(out, str) and "\n" not in out and expect in out


def test_chat_system_asks_when_unsure():
    assert "ask one short question" in meeting._CHAT_SYSTEM


def test_candidates_match_plural_and_singular(tmp_path):
    root = _brain(tmp_path, ["worlds-game", "ariana-world", "guitar-app"])
    managers.set_ask(root, "ariana-world", "tonight?")
    got = meeting.candidates(root, "do u remember the world game project?", T)
    assert got[0] == "worlds-game"
    assert meeting.candidates(root, "any guitars?", T)[0] == "guitar-app"


def test_turns_are_logged_and_log_failure_is_ignored(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(logs))
    brain = _brain(tmp_path / "b", ["alpha"])
    assert meeting.say(brain, "alpha", "how is it", Chain(answer="Fine."), T) == "Fine."
    meeting.kai_route(brain, "alpha status", Chain(picks=["alpha"]), T)
    rows = [json.loads(x) for f in logs.glob("*.jsonl") for x in f.read_text().splitlines()]
    assert len(rows) == 2
    assert rows[0]["project"] == "alpha" and rows[0]["user"] == "how is it"
    assert rows[0]["reply"] == "Fine." and rows[0]["context_chars"] > 0
    assert rows[1]["matched_project"] == ["alpha"]
    bad = tmp_path / "file"
    bad.write_text("x")
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(bad / "sub"))  # cannot be created
    assert meeting.say(brain, "alpha", "again", Chain(answer="Ok."), T) == "Ok."
