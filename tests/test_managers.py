from datetime import date

import pytest

from agentic_os import managers


def test_roundtrip(tmp_path):
    m = managers.Manager(project="kai", band="stale", last_contact=date(2026, 10, 1),
                         last_reminded=date(2026, 10, 20), pending=["ask one"], notes=["note a"])
    managers.save_manager(tmp_path, m)
    text = (tmp_path / "kai" / "managers" / "kai.md").read_text()
    assert "band: stale" in text and "- ask one" in text
    assert managers.load_manager(tmp_path, "kai", date(2026, 11, 5)) == m


def test_missing_file_gives_default_active(tmp_path):
    m = managers.load_manager(tmp_path, "new", date(2026, 11, 5))
    assert m.band == "active" and m.last_contact == date(2026, 11, 5)


def test_corrupt_file_resets_and_keeps_backup(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "x.md").write_text("\x00garbage band: nonsense\n")
    m = managers.load_manager(tmp_path, "x", date(2026, 11, 5))
    assert m.band == "active"
    assert (d / "x.md.corrupt").exists()
    assert "band: active" in (d / "x.md").read_text()


def test_tolerant_parse_ignores_unknown_and_bad_dates(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "y.md").write_text("# Manager: y\nband: blocked\nlast_contact: notadate\nfoo: bar\n")
    m = managers.load_manager(tmp_path, "y", date(2026, 11, 5))
    assert m.band == "blocked" and m.last_contact == date(2026, 11, 5)


def test_non_utf8_does_not_crash(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "z.md").write_bytes(b"\xff\xfe\x00bad")
    assert managers.load_manager(tmp_path, "z", date(2026, 11, 5)).band == "active"


def test_path_traversal_rejected(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        managers.load_manager(tmp_path, "../evil", date(2026, 11, 5))


def _m(band, **kw):
    kw.setdefault("last_contact", date(2026, 10, 1))
    return managers.Manager(project="p", band=band, **kw)


T = date(2026, 11, 5)


def test_due_active_only_after_session():
    assert managers.due_since(_m("active"), T) is None
    assert managers.due_since(_m("active", session_pending=True), T) is not None


def test_due_active_once_per_day():
    m = _m("active", session_pending=True, last_reminded=T)
    assert managers.due_since(m, T) is None


def test_due_stale_every_4_days():
    assert managers.due_since(_m("stale", last_reminded=date(2026, 11, 2)), T) is None
    assert managers.due_since(_m("stale", last_reminded=date(2026, 11, 1)), T) == date(2026, 11, 5)


def test_due_stale_never_reminded_uses_last_contact():
    assert managers.due_since(_m("stale", last_contact=date(2026, 11, 3)), T) is None
    assert managers.due_since(_m("stale", last_contact=date(2026, 10, 1)), T) == date(2026, 10, 5)


def test_due_blocked_monthly():
    assert managers.due_since(_m("blocked", last_reminded=date(2026, 10, 7)), T) is None
    assert managers.due_since(_m("blocked", last_reminded=date(2026, 10, 6)), T) == date(2026, 11, 5)


def test_due_completed_45_days():
    assert managers.due_since(_m("completed", last_reminded=date(2026, 9, 22)), T) is None
    assert managers.due_since(_m("completed", last_reminded=date(2026, 9, 21)), T) == date(2026, 11, 5)


def test_hard_completed_never_due():
    m = _m("hard_completed", last_contact=date(2020, 1, 1), session_pending=True)
    assert managers.due_since(m, T) is None


def test_deferred_not_regular_due():
    assert managers.due_since(_m("stale", deferred=True), T) is None


def test_due_managers_oldest_first():
    a = managers.Manager("a", "stale", last_contact=date(2026, 10, 10))
    b = managers.Manager("b", "stale", last_contact=date(2026, 9, 1))
    c = managers.Manager("c", "stale", last_contact=date(2026, 11, 4))
    assert [m.project for m in managers.due_managers([a, b, c], T)] == ["b", "a"]


# --- task 3: session markers -------------------------------------------------

import json
import subprocess
from pathlib import Path


def _brain(tmp_path, projects):
    (tmp_path / "projects").mkdir(parents=True, exist_ok=True)
    for name, path in projects.items():
        (tmp_path / "projects" / f"{name}.md").write_text(
            f"# {name}\n\n**Path:** {path}\n" if path else f"# {name}\n")
    return tmp_path


def _marker(root, cwd, name="1-1.json"):
    d = managers.markers_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps({"cwd": cwd, "t": "2026-11-05T10:00:00"}))


def test_marker_updates_active_manager(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    _marker(root, "/work/kai/src")
    touched = managers.ingest_markers(root, T)
    assert touched == ["kai"]
    m = managers.load_manager(root, "kai", T)
    assert m.last_contact == T and m.session_pending
    assert list(managers.markers_dir(root).glob("*.json")) == []


def test_marker_longest_path_wins(tmp_path):
    root = _brain(tmp_path, {"outer": "/work", "inner": "/work/inner"})
    _marker(root, "/work/inner/x")
    assert managers.ingest_markers(root, T) == ["inner"]


def test_marker_no_prefix_false_match(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    _marker(root, "/work/kai-other")
    assert managers.ingest_markers(root, T) == []


def test_marker_non_active_only_updates_contact(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    managers.save_manager(root, managers.Manager("kai", "stale", last_contact=date(2026, 9, 1)))
    _marker(root, "/work/kai")
    managers.ingest_markers(root, T)
    m = managers.load_manager(root, "kai", T)
    assert m.last_contact == T and not m.session_pending and m.band == "stale"


def test_marker_hard_completed_untouched(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    m0 = managers.Manager("kai", "hard_completed", last_contact=date(2026, 1, 1))
    managers.save_manager(root, m0)
    _marker(root, "/work/kai")
    assert managers.ingest_markers(root, T) == []
    assert managers.load_manager(root, "kai", T) == m0


def test_corrupt_marker_is_deleted_not_fatal(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    d = managers.markers_dir(root)
    d.mkdir(parents=True)
    (d / "a.json").write_text("[1,2")
    (d / "b.json").write_text('"just a string"')
    (d / "c.json").write_text(json.dumps({"cwd": 5}))
    assert managers.ingest_markers(root, T) == []
    assert list(d.glob("*.json")) == []


def test_hook_script_writes_marker(tmp_path):
    import os, shutil
    hook = Path.home() / ".claude" / "hooks" / "kai-session-end.sh"
    if not hook.exists() or not shutil.which("jq"):
        import pytest
        pytest.skip("hook or jq missing")
    env = {**os.environ, "AGENTIC_BRAIN": str(tmp_path)}
    subprocess.run([str(hook)], input='{"cwd": "/work/kai", "transcript_path": "/x"}',
                   text=True, env=env, check=True)
    files = list(managers.markers_dir(tmp_path).glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text())["cwd"] == "/work/kai"
    assert set(json.loads(files[0].read_text())) == {"cwd", "t"}


# --- task 4: reminders + usage ------------------------------------------------

class FakeChain:
    def __init__(self, reply="Ping the owner about the next step.", fail=False):
        self.calls, self.reply, self.fail = [], reply, fail

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages))
        if self.fail:
            from agentic_os.providers import ProviderError
            raise ProviderError("down")
        return self.reply


def _proj(tmp_path, name, plan_lines=50):
    folder = tmp_path / "code" / name
    folder.mkdir(parents=True)
    (folder / "BUILD_PLAN.md").write_text("\n".join(f"plan line {i}" for i in range(1, plan_lines + 1)))
    root = tmp_path / "brain"
    _brain(root, {name: str(folder)})
    return root


def test_reminder_sends_only_manager_file_and_plan_head(tmp_path):
    root = _proj(tmp_path, "kai")
    m = managers.Manager("kai", "stale", last_contact=date(2026, 10, 1), notes=["a note"])
    chain = FakeChain()
    text, tokens = managers.make_reminder(root, m, chain, T)
    assert text == "Ping the owner about the next step." and tokens > 0
    tier, system, msgs = chain.calls[0]
    assert tier == "cheap"
    body = msgs[0].content
    assert "a note" in body and "plan line 40" in body and "plan line 41" not in body


def test_reminder_een_never_calls_provider(tmp_path):
    root = _proj(tmp_path, "eagle-eye-networks")
    m = managers.Manager("eagle-eye-networks", "stale", last_contact=date(2026, 10, 1),
                         notes=["TICKET-123 secret details"])
    chain = FakeChain()
    text, tokens = managers.make_reminder(root, m, chain, T)
    assert chain.calls == [] and tokens == 0
    assert "TICKET" not in text and "eagle-eye-networks" in text


def test_een_detected_by_folder(tmp_path):
    root = _brain(tmp_path, {"videosearch2": "~/Eagle Eye Networks/videosearch", "blue-ocean": "~/Intern Projects/Blue Ocean", "kai": "~/agentic-os"})
    assert managers.is_een(root, "videosearch2") and not managers.is_een(root, "kai")
    assert not managers.is_een(root, "blue-ocean")  # freelance, not work


def test_reminder_provider_failure_falls_back_to_template(tmp_path):
    root = _proj(tmp_path, "kai")
    m = managers.Manager("kai", "stale", last_contact=date(2026, 10, 1))
    text, tokens = managers.make_reminder(root, m, FakeChain(fail=True), T)
    assert "kai" in text and tokens == 0


def test_reminder_multiline_reply_trimmed(tmp_path):
    root = _proj(tmp_path, "kai")
    m = managers.Manager("kai", "stale", last_contact=date(2026, 10, 1))
    text, _ = managers.make_reminder(root, m, FakeChain("line one\nline two " + "x" * 400), T)
    assert "\n" not in text and len(text) <= 160


def test_usage_roundtrip_and_cap(tmp_path):
    assert managers.load_usage(tmp_path, T) == (0, 0)
    managers.add_usage(tmp_path, T, 1000, 1)
    managers.add_usage(tmp_path, T, 500, 1)
    assert managers.load_usage(tmp_path, T) == (1500, 2)
    assert "2026-11-05 tokens=1500 reminders=2" in (tmp_path / "kai/managers/usage.md").read_text()


def test_usage_corrupt_file_resets(tmp_path):
    p = tmp_path / "kai" / "managers" / "usage.md"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"\xff\xfe junk")
    assert managers.load_usage(tmp_path, T) == (0, 0)


def test_cap_blocks_call(tmp_path):
    root = _proj(tmp_path, "kai")
    managers.add_usage(root, T, managers.DAILY_TOKEN_CAP - 10, 0)
    m = managers.Manager("kai", "stale", last_contact=date(2026, 10, 1))
    chain = FakeChain()
    text, tokens = managers.make_reminder(root, m, chain, T)
    assert text is None and chain.calls == []


# --- task 5: delivery, throttle, deferred -------------------------------------

from datetime import datetime

NOW = datetime(2026, 11, 5, 12, 0)


class Notes:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def __call__(self, title, body):
        if self.fail:
            raise RuntimeError("osascript down")
        self.sent.append((title, body))


def _stale(root, name, contact):
    managers.save_manager(root, managers.Manager(name, "stale", last_contact=contact))


def _ack(root):
    """He looked: repeats stop, so these tests see only NEW reminders."""
    managers.ack_all(root, NOW.date())


def _tick(root, chain=None, notes=None, place="other"):
    notes = notes if notes is not None else Notes()
    managers.tick(root, NOW, lambda: chain or FakeChain(), notes, lambda: place)
    return notes


def test_throttle_two_per_day_oldest_first(tmp_path):
    root = _brain(tmp_path, {})
    for i, d in enumerate([date(2026, 10, 3), date(2026, 9, 1), date(2026, 10, 1), date(2026, 8, 1)]):
        _stale(root, f"p{i}", d)
    notes = _tick(root)
    assert [t for t, _ in notes.sent] == ["Kai: p3", "Kai: p1"]
    _ack(root)
    # same day, second tick sends nothing more
    assert _tick(root).sent == []
    # next day: the next oldest two
    managers.tick(root, datetime(2026, 11, 6, 9), lambda: FakeChain(), notes, lambda: "other")
    assert [t for t, _ in notes.sent][2:] == ["Kai: p2", "Kai: p0"]


def test_no_double_fire_after_restart(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    first = _tick(root)
    assert len(first.sent) == 1
    _ack(root)
    # "restart": everything is re-read from files
    assert _tick(root).sent == []
    later = datetime(2026, 11, 7, 9)  # 2 days later, inside the 4-day window
    n = Notes()
    managers.tick(root, later, lambda: FakeChain(), n, lambda: "other")
    assert n.sent == []
    n = Notes()
    managers.tick(root, datetime(2026, 11, 9, 9), lambda: FakeChain(), n, lambda: "other")
    assert len(n.sent) == 1


def test_hard_completed_zero_calls_zero_notifications(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("done", "hard_completed",
                          last_contact=date(2020, 1, 1), session_pending=True, deferred=True))
    chain, notes = FakeChain(), Notes()
    managers.tick(root, NOW, lambda: chain, notes, lambda: "home")
    assert chain.calls == [] and notes.sent == []


def test_cap_holds_when_two_due_at_once(tmp_path):
    root = _proj(tmp_path, "a")
    _brain(root, {"a": str(tmp_path / "code" / "a"), "b": str(tmp_path / "code" / "a")})
    _stale(root, "a", date(2026, 9, 1))
    _stale(root, "b", date(2026, 9, 2))
    managers.add_usage(root, NOW.date(), managers.DAILY_TOKEN_CAP - 500, 0)
    chain, notes = FakeChain(), Notes()
    managers.tick(root, NOW, lambda: chain, notes, lambda: "other")
    assert len(chain.calls) == 1 and len(notes.sent) == 1
    tokens, _ = managers.load_usage(root, NOW.date())
    assert tokens <= managers.DAILY_TOKEN_CAP


def test_een_notification_names_project_only(tmp_path):
    root = _brain(tmp_path, {"eagle-eye-networks": "~/Eagle Eye Networks"})
    managers.save_manager(root, managers.Manager("eagle-eye-networks", "stale",
                          last_contact=date(2026, 9, 1), notes=["VID-123 fix auth bug"],
                          pending=["VID-123 fix auth bug"]))
    chain, notes = FakeChain(), Notes()
    managers.tick(root, NOW, lambda: chain, notes, lambda: "other")
    assert chain.calls == []
    assert len(notes.sent) == 1 and "VID-123" not in " ".join(notes.sent[0])


def test_notify_failure_does_not_crash_or_refire(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    managers.tick(root, NOW, lambda: FakeChain(), Notes(fail=True), lambda: "other")
    assert _tick(root).sent == []


def test_deferred_fires_at_home_only(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "stale", last_contact=date(2026, 9, 1),
                          deferred=True, deferred_text="Look at a tonight", deferred_since=date(2026, 11, 1)))
    chain = FakeChain()
    assert _tick(root, chain, place="office").sent == []
    n = _tick(root, chain, place="home")
    assert n.sent == [("Kai: a", "Look at a tonight")]
    assert chain.calls == []  # deferred text is reused, zero tokens
    m = managers.load_manager(root, "a", NOW.date())
    assert not m.deferred and m.last_reminded == NOW.date()


def test_place_not_read_without_deferred(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 11, 4))
    def boom():
        raise AssertionError("place read")
    managers.tick(root, NOW, lambda: FakeChain(), Notes(), boom)


def test_place_error_is_not_fatal(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "stale", last_contact=date(2026, 9, 1), deferred=True))
    def boom():
        raise OSError("no net")
    managers.tick(root, NOW, lambda: FakeChain(), Notes(), boom)


def test_active_session_end_reminder_once(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "active", last_contact=NOW.date(), session_pending=True))
    assert len(_tick(root).sent) == 1
    assert _tick(root).sent == []
    assert not managers.load_manager(root, "a", NOW.date()).session_pending


# --- task 6: band-change suggestions -------------------------------------------

def test_suggests_stale_after_25_days_but_never_moves_band(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "active", last_contact=date(2026, 10, 10)))
    chain, notes = FakeChain(), Notes()
    managers.tick(root, NOW, lambda: chain, notes, lambda: "other")
    assert chain.calls == []
    assert len(notes.sent) == 1
    body = notes.sent[0][1]
    assert "26 days" in body and "stale" in body and "agentic managers reply a stale" in body
    assert managers.load_manager(root, "a", NOW.date()).band == "active"


def test_no_suggestion_before_25_days(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "active", last_contact=date(2026, 10, 12)))
    assert _tick(root).sent == []


def test_suggestion_repeats_no_sooner_than_7_days(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "active", last_contact=date(2026, 10, 1)))
    n = Notes()
    managers.tick(root, NOW, lambda: FakeChain(), n, lambda: "other")
    _ack(root)
    managers.tick(root, datetime(2026, 11, 8, 9), lambda: FakeChain(), n, lambda: "other")
    assert len(n.sent) == 1
    managers.tick(root, datetime(2026, 11, 12, 9), lambda: FakeChain(), n, lambda: "other")
    assert len(n.sent) == 2


def test_no_suggestion_for_other_bands(tmp_path):
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "completed", last_contact=date(2026, 9, 1),
                          last_reminded=NOW.date()))
    assert _tick(root).sent == []


# --- meeting room task 1: new fields -----------------------------------------

def test_new_fields_round_trip(tmp_path):
    m = managers.Manager(project="kai", character="🦊", personality="dry and blunt",
                         ask="tonight?", green_light="yes",
                         deadlines=["2026-11-20 ship beta", "2026-12-01 demo"],
                         last_contact=date(2026, 11, 1))
    managers.save_manager(tmp_path, m)
    assert managers.load_manager(tmp_path, "kai", date(2026, 11, 5)) == m


def test_old_file_without_new_fields_loads(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "old.md").write_text("# Manager: old\nband: stale\nlast_contact: 2026-10-01\n"
                              "\n## Pending asks\n- one\n\n## Notes\n- n\n")
    m = managers.load_manager(tmp_path, "old", date(2026, 11, 5))
    assert m.band == "stale" and m.pending == ["one"]
    assert (m.character, m.personality, m.ask, m.green_light, m.deadlines) == ("", "", "", "", [])


def test_default_character_is_stable_and_an_emoji():
    a = managers.default_character("worlds-game")
    assert a == managers.default_character("worlds-game") and a
    assert len({managers.default_character(f"p{i}") for i in range(30)}) > 3


def test_bad_green_light_and_deadline_lines_ignored(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "x.md").write_text("# Manager: x\nband: active\ngreen_light: maybe\n"
                            "\n## Deadlines\n- not a date\n- 2026-11-20 real one\n")
    m = managers.load_manager(tmp_path, "x", date(2026, 11, 5))
    assert m.green_light == "" and m.deadlines == ["2026-11-20 real one"]


# --- meeting room task 2: asks, deadlines, green light ------------------------

def test_tick_sets_ask(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    notes = _tick(root, FakeChain(reply="Is a still parked?"))
    assert notes.sent
    assert managers.load_manager(root, "a", NOW.date()).ask == "Is a still parked?"


def test_green_clears_ask(tmp_path):
    root = _brain(tmp_path, {"a": None})
    managers.save_manager(root, managers.Manager("a", ask="tonight?"))
    managers.green(root, "a", "yes", T)
    m = managers.load_manager(root, "a", T)
    assert m.ask == "" and m.green_light == "yes" and m.band == "active"


def test_reply_clears_ask(tmp_path):
    root = _brain(tmp_path, {"a": None})
    managers.set_ask(root, "a", "tonight?")
    managers.reply(root, "a", "stale", T)
    assert managers.load_manager(root, "a", T).ask == ""


def test_green_stop_blocks(tmp_path):
    root = _brain(tmp_path, {"a": None})
    managers.set_ask(root, "a", "tonight?")
    managers.green(root, "a", "stop", T)
    m = managers.load_manager(root, "a", T)
    assert m.band == "blocked" and m.green_light == "stop" and m.ask == ""


def test_green_rejects_bad_word_and_unknown_project(tmp_path):
    import pytest
    root = _brain(tmp_path, {"a": None})
    with pytest.raises(ValueError):
        managers.green(root, "a", "maybe", T)
    with pytest.raises(ValueError):
        managers.green(root, "ghost", "yes", T)


def test_deadline_sorted(tmp_path):
    root = _brain(tmp_path, {"a": None})
    managers.add_deadline(root, "a", date(2026, 12, 1), "demo")
    managers.add_deadline(root, "a", date(2026, 11, 20), "beta")
    assert managers.load_manager(root, "a", T).deadlines == ["2026-11-20 beta", "2026-12-01 demo"]


def test_set_and_clear_ask(tmp_path):
    root = _brain(tmp_path, {"a": None})
    managers.set_ask(root, "a", "line one\nline two")
    assert managers.load_manager(root, "a", T).ask == "line one line two"
    managers.clear_ask(root, "a")
    assert managers.load_manager(root, "a", T).ask == ""


# --- presence gating -----------------------------------------------------------

def test_tick_not_present_does_nothing(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    chain, notes = FakeChain(), Notes()
    before = (root / "kai" / "managers" / "a.md").read_text()
    out = managers.tick(root, NOW, lambda: chain, notes, lambda: "other", present_fn=lambda: False)
    assert out == [] and notes.sent == []
    assert (root / "kai" / "managers" / "a.md").read_text() == before
    assert managers.load_usage(root, NOW.date()) == (0, 0)
    assert not (root / "kai" / "managers" / "usage.md").exists()


def test_tick_sends_after_he_returns(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    notes = Notes()
    managers.tick(root, NOW, lambda: FakeChain(), notes, lambda: "other", present_fn=lambda: False)
    assert notes.sent == []
    managers.tick(root, NOW, lambda: FakeChain(), notes, lambda: "other", present_fn=lambda: True)
    assert len(notes.sent) == 1


def test_tick_not_present_leaves_markers(tmp_path):
    root = _brain(tmp_path, {})
    md = managers.markers_dir(root)
    md.mkdir(parents=True)
    (md / "1.json").write_text("{}")
    managers.tick(root, NOW, lambda: FakeChain(), Notes(), lambda: "other", present_fn=lambda: False)
    assert (md / "1.json").exists()


# --- repeats until checked -------------------------------------------------------

from datetime import timedelta


def _ask(root, name, text, notified, acked=False):
    managers.save_manager(root, managers.Manager(
        name, "active", last_contact=NOW.date(), ask=text, ask_since=NOW.date(),
        last_notified=notified, acked=acked))


def _tick_at(root, when, notes, chain=None):
    chain = chain or FakeChain()
    managers.tick(root, when, lambda: chain, notes, lambda: "other", present_fn=lambda: True)
    return chain


def test_repeat_after_60_minutes_not_before(tmp_path):
    root = _brain(tmp_path, {"a": None})
    _ask(root, "a", "tonight?", NOW)
    notes = Notes()
    _tick_at(root, NOW + timedelta(minutes=59), notes)
    assert notes.sent == []
    _tick_at(root, NOW + timedelta(minutes=60), notes)
    assert notes.sent == [("Kai: a", "tonight?")]
    _tick_at(root, NOW + timedelta(minutes=90), notes)  # 30 min after the repeat
    assert len(notes.sent) == 1
    _tick_at(root, NOW + timedelta(minutes=120), notes)
    assert len(notes.sent) == 2


def test_acked_ask_does_not_repeat(tmp_path):
    root = _brain(tmp_path, {"a": None})
    _ask(root, "a", "tonight?", NOW, acked=True)
    notes = Notes()
    _tick_at(root, NOW + timedelta(hours=5), notes)
    assert notes.sent == []


def test_combined_banner(tmp_path):
    root = _brain(tmp_path, {n: None for n in "abc"})
    for n in "abc":
        _ask(root, n, f"ask {n}", NOW)
    notes = Notes()
    _tick_at(root, NOW + timedelta(hours=1), notes)
    assert notes.sent == [("Kai", "3 managers are waiting: a, b, c")]


def test_combined_banner_caps_names(tmp_path):
    root = _brain(tmp_path, {n: None for n in "abcdefg"})
    for n in "abcdefg":
        _ask(root, n, f"ask {n}", NOW)
    notes = Notes()
    _tick_at(root, NOW + timedelta(hours=1), notes)
    assert notes.sent == [("Kai", "7 managers are waiting: a, b, c, d and 3 more")]


def test_repeats_cost_zero_tokens_and_skip_the_daily_limit(tmp_path):
    root = _brain(tmp_path, {"a": None})
    _ask(root, "a", "tonight?", NOW)
    managers.add_usage(root, NOW.date(), 0, managers.MAX_REMINDERS_PER_DAY)  # limit used up
    chain, notes = FakeChain(), Notes()
    _tick_at(root, NOW + timedelta(hours=1), notes, chain)
    assert len(notes.sent) == 1 and chain.calls == []
    assert managers.load_usage(root, NOW.date()) == (0, managers.MAX_REMINDERS_PER_DAY)


def test_repeat_restart_safe(tmp_path):
    root = _brain(tmp_path, {"a": None})
    _ask(root, "a", "tonight?", NOW)
    when = NOW + timedelta(hours=1)
    notes = Notes(fail=True)  # banner fails after state is saved
    _tick_at(root, when, notes)
    m = managers.load_manager(root, "a", NOW.date())
    assert m.last_notified == when
    again = Notes()
    _tick_at(root, when + timedelta(minutes=5), again)  # "restart": all state from files
    assert again.sent == []


def test_new_reminder_sets_last_notified_and_new_ask_resets_ack(tmp_path):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    _tick(root)
    m = managers.load_manager(root, "a", NOW.date())
    assert m.last_notified == NOW and m.acked is False
    managers.ack_project(root, "a", NOW.date())
    managers.set_ask(root, "a", "new question?")
    m = managers.load_manager(root, "a", NOW.date())
    assert m.acked is False and m.last_notified is None


def test_old_file_without_new_fields_loads(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "o.md").write_text("# Manager: o\nband: active\nask: hi\n")
    m = managers.load_manager(tmp_path, "o", NOW.date())
    assert m.ask == "hi" and m.last_notified is None and m.acked is False
    notes = Notes()
    _tick_at(tmp_path, NOW + timedelta(hours=9), notes)
    assert notes.sent == []  # a legacy ask never notified: no sudden repeat


def test_new_reminders_still_limited_but_repeats_still_run(tmp_path):
    root = _brain(tmp_path, {})
    for i in range(3):
        _stale(root, f"p{i}", date(2026, 9, 1 + i))
    notes = Notes()
    _tick_at(root, NOW, notes)
    assert len(notes.sent) == 2  # limit of 2 new
    _tick_at(root, NOW + timedelta(hours=1), notes)
    assert len(notes.sent) == 3 and notes.sent[2][0] == "Kai"  # one combined repeat, no third new one


def _fake_job(project="a", status="finished"):
    from agentic_os import builds
    return builds.Job(id="j1", project=project, request="add dark mode", status=status)


@pytest.mark.parametrize("word", ["done", "closed"])
def test_reply_done_closed_blocked_by_open_build_job(tmp_path, monkeypatch, word):
    from agentic_os import builds
    root = _brain(tmp_path, {"a": None})
    monkeypatch.setattr(builds, "open_jobs", lambda r, p: [_fake_job()])
    before = managers.load_manager(root, "a", T).band
    with pytest.raises(ValueError, match="build job"):
        managers.reply(root, "a", word, T)
    assert managers.load_manager(root, "a", T).band == before


def test_reply_other_words_ignore_open_build_job(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, {"a": None})
    monkeypatch.setattr(builds, "open_jobs", lambda r, p: [_fake_job()])
    assert "blocked" in managers.reply(root, "a", "blocked", T)


def _note(tmp_path, name, text):
    d = tmp_path / "projects"
    d.mkdir(exist_ok=True)
    (d / f"{name}.md").write_text(text)


def test_about_order_and_cap(tmp_path):
    _note(tmp_path, "p", "# P\n\nFirst para here.\n\n## What it is\nSection text.\n\n## Current state\nStatus line\n")
    assert managers.about(tmp_path, "p") == "Section text."
    (tmp_path / "kai" / "managers").mkdir(parents=True)
    (tmp_path / "kai" / "managers" / "q.md").write_text("# Manager: q\nband: active\nwhat: A thing.\n")
    _note(tmp_path, "q", "# Q\n\nProse para.\n")
    assert managers.about(tmp_path, "q") == "A thing."
    _note(tmp_path, "r", "# R\n\nProse para one.\nstill one.\n\n- Status: x\n")
    assert managers.about(tmp_path, "r") == "Prose para one. still one."
    (tmp_path / "kai" / "about").mkdir(parents=True)
    (tmp_path / "kai" / "about" / "p.md").write_text("---\nx: 1\n---\n# P\n\n" + "a" * 2000)
    assert managers.about(tmp_path, "p") == "a" * 1500


def test_about_blank_for_work_projects(tmp_path):
    _note(tmp_path, "w", "# W\n\n**Path:** ~/Eagle Eye Networks/w\n\nSecret work text.\n")
    assert managers.about(tmp_path, "w") == ""
    _note(tmp_path, "videosearch", "# VS\n\nText.\n")
    assert managers.about(tmp_path, "videosearch") == ""


def test_is_een_work_names_and_note_text(tmp_path):
    assert managers.is_een(tmp_path, "videosearch")
    assert managers.is_een(tmp_path, "eagle-eye-networks")
    assert not managers.is_een(tmp_path, "blue-ocean")
    _note(tmp_path, "z", "# Z\n\n**Status:** active, built at Eagle Eye Networks.\n")
    assert managers.is_een(tmp_path, "z")
    _note(tmp_path, "ok", "# OK\n\nPersonal toy.\n")
    assert not managers.is_een(tmp_path, "ok")


# --- heartbeat seeds new project notes -------------------------------------------

def test_tick_seeds_new_project_note(tmp_path, capsys):
    root = _brain(tmp_path, {"newproj": None})
    assert not (root / "kai" / "managers" / "newproj.md").exists()
    _tick(root)
    assert (root / "kai" / "managers" / "newproj.md").exists()
    assert "new manager for newproj" in capsys.readouterr().out


def test_tick_seed_keeps_existing_manager(tmp_path):
    root = _brain(tmp_path, {"a": None})
    _stale(root, "a", date(2026, 11, 4))
    path = root / "kai" / "managers" / "a.md"
    before = path.read_text()
    _tick(root)
    assert path.read_text() == before


def test_tick_survives_failing_seed(tmp_path, monkeypatch, capsys):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))

    def boom(*a, **k):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(managers, "seed", boom)
    notes = _tick(root)
    assert [t for t, _ in notes.sent] == ["Kai: a"]
    assert "seed failed: disk gone" in capsys.readouterr().out


def test_ntfy_ask_never_raises(monkeypatch):
    from agentic_os import managers, ntfy
    calls = []
    monkeypatch.setattr(ntfy, "alert_ask", lambda: calls.append(1))
    managers._ntfy_ask()
    monkeypatch.setattr(ntfy, "alert_ask", lambda: 1 / 0)
    managers._ntfy_ask()
    assert calls == [1]


@pytest.fixture
def ntfy_calls(monkeypatch, tmp_path):
    from agentic_os import ntfy
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    calls = []
    monkeypatch.setattr(ntfy, "alert_ask", lambda projects=None, repeat=False: calls.append((projects, repeat)))
    return calls


def test_one_phone_alert_per_tick_for_many_questions(tmp_path, ntfy_calls):
    root = _brain(tmp_path, {})
    _stale(root, "a", date(2026, 9, 1))
    _stale(root, "b", date(2026, 9, 2))
    notes = _tick(root, chain=FakeChain(reply="Anything new on it?"))
    assert len(notes.sent) == 2
    assert len(ntfy_calls) == 1
    assert sorted(ntfy_calls[0][0]) == ["a", "b"] and ntfy_calls[0][1] is False


def test_no_phone_alert_for_a_statement(tmp_path, ntfy_calls):
    assert managers.is_real_question("Move x to stale? Reply: agentic managers reply x stale")
    assert not managers.is_real_question("Check in on x.")
    root = _brain(tmp_path, {})
    managers.save_manager(root, managers.Manager("a", "stale", last_contact=date(2026, 9, 1)))
    chain = FakeChain(reply="Nothing new to report.")
    notes = Notes()
    managers.tick(root, NOW, lambda: chain, notes, lambda: "other")
    assert len(notes.sent) == 1 and chain.calls  # the banner still shows
    assert ntfy_calls == []


def test_repeat_alert_only_for_questions_and_flagged_repeat(tmp_path, ntfy_calls):
    root = _brain(tmp_path, {"a": None, "b": None})
    _ask(root, "a", "tonight?", NOW)
    _ask(root, "b", "just a note", NOW)
    _tick_at(root, NOW + timedelta(hours=1), Notes())
    assert ntfy_calls == [(["a"], True)]
