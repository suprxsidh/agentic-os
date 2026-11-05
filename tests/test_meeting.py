import json
from datetime import date

from agentic_os import managers, meeting

T = date(2026, 11, 5)


class Chain:
    """Fake provider chain. Routing calls get `picks`; chat calls get `answer`."""

    def __init__(self, picks=None, answer="Short answer.", fail=False, route_text=None):
        self.calls, self.picks, self.answer, self.fail = [], picks or [], answer, fail
        self.route_text = route_text

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages))
        if self.fail:
            from agentic_os.providers import ProviderError
            raise ProviderError("down")
        if system == meeting._ROUTE_SYSTEM:
            return self.route_text if self.route_text is not None else \
                json.dumps({"picked": self.picks, "note": "Which one?"})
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
    assert len(out) == 6 and len(chain.calls) == 6
    called = [m.project for m in managers.list_managers(root, T)]
    assert len(meeting.seat(root, T, called, [])) == 6


def test_live_cap_hit_mid_broadcast_rest_say_out_of_budget(tmp_path, monkeypatch):
    root = _brain(tmp_path, ["a", "b", "c"])
    probe = Chain()
    meeting.say(root, "a", "ideas?", probe, T)
    _tier, system, msgs = probe.calls[0]
    need = managers.est_tokens(system) + managers.est_tokens(msgs[0].content) + meeting.CHAT_OUTPUT_RESERVE
    (root / "kai" / "managers" / "usage.md").unlink()
    monkeypatch.setattr(meeting, "LIVE_DAILY_CAP", need + 50)  # room for exactly one call
    chain = Chain()
    out = meeting.broadcast(root, "ideas?", chain, T)
    assert out["a"] == "Short answer."
    assert out["b"] == meeting.OUT_OF_BUDGET and out["c"] == meeting.OUT_OF_BUDGET
    assert len(chain.calls) == 1
    assert managers.load_live(root, T) <= need + 50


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
    assert "plan line 40" in user and "plan line 41" not in user and "hello" in user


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
    assert len(d) <= 800
    assert d.index("built the engine") < d.index("third point") < d.index("Blocked on: the API key")
    assert d.index("Blocked on") < d.index("Next 3: ship")
    assert "fourth point" not in d and "intro junk" not in d
    assert "Next 3: ship, test, write docs." in d


def test_digest_unstructured_note_uses_first_800_chars_after_title(tmp_path):
    _note(tmp_path, "b", "# b\n" + "x" * 2000)
    d = managers.digest(tmp_path, "b")
    assert d == "x" * 800


def test_digest_missing_or_bad_file_gives_empty_string(tmp_path):
    assert managers.digest(tmp_path, "nope") == ""
    assert managers.digest(tmp_path, "../x") == ""
