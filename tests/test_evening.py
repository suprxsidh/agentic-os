import json
from datetime import date, datetime

import pytest

from agentic_os import cli, evening, inbox, managers, meeting, record
from agentic_os.ui import scheduler

THU_EVE = datetime(2026, 11, 12, 19, 30)   # Thursday evening
THU_DAY = datetime(2026, 11, 12, 15, 0)
SAT_EVE = datetime(2026, 11, 14, 20, 0)
TODAY = date(2026, 11, 12)

NOTES = {
    "exam-proj": "# exam-proj\n**Status:** active\n**Last touched:** 2026-11-10\n## Next 3 actions\n"
                 "1. Do the practice paper, user only.\n2. Mark it.\n",
    "deck": "# deck\n**Status:** v1 built. Awaiting user-witnessed smoke test.\n**Last touched:** 2026-08-27\n"
            "## Next 3 actions\n1. User flips the iTerm toggle to live-test focus (see the deck notes folder for more).\n",
    "blockd": "# blockd\n**Status:** active\n**Blocked on:** user must enable the toggle first.\n"
              "**Next 3 actions:** (1) Enable it. (2) Rerun.\n",
    "calm": "# calm\n**Status:** active\n**Last touched:** 2026-11-11\n**Next 3 actions:**\n1. ~~Old thing~~\n"
            "2. Wire the screen **tonight**.\n",
    "nostep": "# nostep\n**Status:** active\nBlocked on: nothing known. Next 3: not set yet (ask Suprasidh).\n",
    "vault-logic": "# vault-logic\nDaily noir puzzle game with a solver.\n**Status:** active\n",
    "newer-stale": "# newer-stale\nA small tool.\n**Status:** active\n",
    "paused-proj": "# paused-proj\n**Status:** paused since September\n",
    "dropped-proj": "# dropped-proj\n**Status:** DROPPED 2026-08-23\n",
    "done-proj": "# done-proj\n**Status:** done\n",
    "past-proj": "# past-proj\n**Status:** active\n",
    "videosearch": "# videosearch\n**Status:** active\n",
    "vyoma": "# vyoma\n**Status:** active\n**Next 3 actions:** 1. Ship it.\n",
    "coding-projects": "# coding-projects\n**Status:** active\n",
}
BANDS = {"deck": "stale", "vault-logic": "stale", "newer-stale": "stale", "paused-proj": "stale",
         "dropped-proj": "stale", "done-proj": "hard_completed", "blockd": "blocked"}
CONTACT = {"vault-logic": date(2026, 9, 14), "newer-stale": date(2026, 10, 20),
           "paused-proj": date(2026, 7, 1), "dropped-proj": date(2026, 7, 1), "deck": date(2026, 8, 27)}


@pytest.fixture
def brain(tmp_path, monkeypatch):
    for k, v in {"KAI_LEDGER_DIR": "ledger", "KAI_INBOX_DIR": "inbox", "KAI_ROOM_LOG_DIR": "roomlog",
                 "KAI_EVENING_STATE": "evening.json", "KAI_SCHEDULE_FILE": "schedule.json"}.items():
        monkeypatch.setenv(k, str(tmp_path / v))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("KAI_NOW", raising=False)
    monkeypatch.setattr(cli, "brain_root", lambda: tmp_path)
    (tmp_path / "projects").mkdir()
    for name, text in NOTES.items():
        (tmp_path / "projects" / f"{name}.md").write_text(text)
        m = managers.Manager(project=name, band=BANDS.get(name, "active"), last_contact=CONTACT.get(name))
        if name == "exam-proj":
            m.deadlines = ["2026-11-14 Physics exam"]
        if name == "past-proj":
            m.deadlines = ["2026-10-01 demo"]
        managers.save_manager(tmp_path, m)
    return tmp_path


def card(brain, t=THU_EVE, force=True):
    return evening.opening(brain, t, force=force)


# ---- ranking and exclusions ----
def test_ranking_order_and_reasons(brain):
    picks = card(brain)["picks"]
    assert [p["project"] for p in picks] == ["exam-proj", "deck", "blockd"]
    assert "Physics exam in 2 days (2026-11-14)" in picks[0]["reason"]
    assert picks[1]["reason"] == "a test is waiting on you" and picks[1]["test"] is True
    assert picks[2]["reason"] == "blocked on you"


def test_exam_within_three_days_beats_everything(brain):
    m = managers.load_manager(brain, "calm", TODAY)
    m.deadlines = ["2026-11-20 report"]
    managers.save_manager(brain, m)
    assert card(brain)["picks"][0]["project"] == "exam-proj"


def test_exclusions(brain):
    c = card(brain)
    text = c["text"]
    for gone in ("videosearch", "vyoma", "done-proj", "dropped-proj", "paused-proj", "coding-projects", "past-proj:"):
        assert gone not in [p["project"] for p in c["picks"]]
    allnames = [p["project"] for p in evening._rank(brain, TODAY, evening._eligible(brain, TODAY)[0])]
    for gone in ("videosearch", "vyoma", "done-proj", "dropped-proj", "paused-proj", "coding-projects", "past-proj"):
        assert gone not in allnames
    assert c["passed"] == ["past-proj"] and "past-proj: its date (2026-10-01) passed. Close it?" in text
    assert c["stale"] == "vault-logic"  # paused and dropped stale projects are never offered


# ---- first step ----
def test_next_step_formats():
    n = evening.next_step
    assert n(["## Next 3 actions", "", "1. (User) Do a live test of Practice mode, now.", "2. x"]) == "Do a live test of Practice mode, now"
    assert n(["**Next 3 actions:** (1) Enable it. (2) Rerun."]) == "Enable it"
    assert n(["## Next 3 actions", "1. ~~Old~~", "2. Wire the screen."]) == "Wire the screen"
    assert n(["Blocked on: nothing known. Next 3: not set yet (ask Suprasidh)."]) == ""
    assert n(["## Next 3 actions", "1. old", "## later", "## Next 3 actions", "1. newest step"]) == "newest step"
    assert n(["no steps here"]) == ""
    long = n(["## Next 3", "1. " + "word " * 60])
    assert len(long) <= evening.STEP_CHARS + 3 and long.endswith("...")
    assert "—" not in n(["## Next 3", "1. fix it — then ship → done"])


def test_pick_lines_use_notes_only(brain):
    text = card(brain)["text"]
    assert "1. exam-proj: Physics exam in 2 days (2026-11-14). 10 min: Do the practice paper, user only." in text
    assert "10 min: Flip the iTerm toggle to live-test focus." in text  # long parenthetical dropped
    nostep = next(r for r in evening._rank(brain, TODAY, evening._eligible(brain, TODAY)[0]) if r["project"] == "nostep")
    assert nostep["step"] == "" and evening.NO_STEP in evening._pick_line(1, nostep)
    assert "no next step in my notes, want to define one?" in evening._pick_line(1, nostep).lower()


# ---- once per evening, variants ----
def test_once_per_evening(brain):
    first = evening.opening(brain, THU_EVE)
    assert first["show"] is True and "Tonight:" in first["text"]
    again = evening.opening(brain, datetime(2026, 11, 12, 22, 0))
    assert again["show"] is False and again["text"] == ""
    assert evening.opening(brain, datetime(2026, 11, 13, 0, 30))["show"] is False  # still Thursday evening
    assert evening.opening(brain, datetime(2026, 11, 12, 22, 0), force=True)["show"] is True  # "what's tonight"
    assert evening.opening(brain, datetime(2026, 11, 13, 19, 0))["show"] is True  # next evening
    assert json.loads((brain / "evening.json").read_text())["shown"] == "2026-11-13:eve"


def test_weekday_day_shows_again_after_18(brain):
    assert evening.opening(brain, THU_DAY)["show"] is True
    assert evening.opening(brain, THU_DAY.replace(hour=16))["show"] is True  # day card spends nothing
    assert "shown" not in json.loads((brain / "evening.json").read_text())
    assert evening.opening(brain, THU_EVE)["show"] is True
    assert evening.opening(brain, THU_EVE.replace(hour=21))["show"] is False


def test_evening_slot_unspent_by_day_card(brain):
    evening.opening(brain, THU_DAY)
    assert evening.opening(brain, THU_EVE)["variant"] == "weekday-evening"
    assert evening.opening(brain, SAT_EVE)["show"] is True
    assert evening.opening(brain, SAT_EVE)["show"] is False  # weekend card still once


def test_imperative_real_lines():
    n = lambda t: evening.next_step(["## Next 3 actions", "1. " + t])
    assert n("User flips iTerm Python API toggle to live-test focus/send-text/allow") == \
        "Flip iTerm Python API toggle to live-test focus/send-text/allow"
    assert n("User creates a Supabase project and fills .env.local when ready for real multi-phase play") == \
        "Create a Supabase project and fills .env.local when ready for real multi-phase play"
    got = n("User does a real webcam/speaker pass covering everything, now including the 3 new fixes plus the karaoke...")
    assert got.startswith("Do a real webcam/speaker pass covering everything") and got.endswith("...")
    assert len(got) <= 93
    assert n("Suprasidh runs the suite") == "Run the suite"
    assert n("User needs to enable the toggle") == "Enable the toggle"
    assert n("Fix the bug") == "Fix the bug"
    assert n("User pushes the branch") == "Push the branch"


def test_graveyard_skips_trackers_and_portfolio(brain):
    for name, text in {"opencode-portfolio": "# opencode-portfolio\nTracker.\n**Status:** active\n",
                       "hdr-tracker": "# hdr-tracker\nThis is the tracker note.\n",
                       "hdr-marker": "# hdr-marker\n**Status:** marker note\n",
                       "freel": "# freel\n**Status:** active\n"}.items():
        (brain / "projects" / f"{name}.md").write_text(text)
        band = "freelance" if name == "freel" else "stale"
        managers.save_manager(brain, managers.Manager(project=name, band=band, last_contact=date(2026, 1, 1)))
    # header-only check: "tracker" in the title or status line
    (brain / "projects" / "hdr-tracker.md").write_text("# hdr-tracker tracker\n")
    c = card(brain)
    assert c["stale"] == "vault-logic"


def test_variants(brain):
    eve, day, wk = card(brain, THU_EVE), card(brain, THU_DAY), card(brain, SAT_EVE)
    assert (eve["variant"], day["variant"], wk["variant"]) == ("weekday-evening", "weekday-day", "weekend")
    assert "Graveyard minute: vault-logic" in eve["text"] and eve["choices"] == ["Revive", "Park", "Done", "Kill"]
    assert "Graveyard" in day["text"]
    assert "Graveyard" not in wk["text"] and wk["choices"] == [] and wk["stale"] == ""
    assert len(day["text"].splitlines()[0]) < len(eve["text"].splitlines()[0]) + 20
    assert [p["project"] for p in day["picks"]] == [p["project"] for p in eve["picks"]]
    for c in (eve, day, wk):
        first = c["text"].splitlines()[0]
        assert "Suprasidh" in first and "—" not in c["text"] and "–" not in c["text"] and "\x00" not in c["text"]
    assert "Saturday" in wk["text"].splitlines()[0] or wk["text"].startswith("Saturday")


def test_greeting_varies_by_day(brain):
    firsts = {card(brain, datetime(2026, 11, d, 19, 0))["text"].splitlines()[0] for d in (9, 10, 11, 12, 13)}
    assert len(firsts) >= 4


# ---- last night ----
def test_last_night_line(brain):
    assert "Last night" not in card(brain)["text"]
    record.record(brain, [{"kind": "state", "project": "calm", "status": "stale", "text": ""}],
                  "calm is stale", "room", date(2026, 11, 11))
    rows = record.read_ledger(brain)
    rows[-1]["t"] = "2026-11-11T22:10:00"
    (brain / "ledger" / "ledger.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    log = brain / "roomlog"
    log.mkdir()
    (log / "2026-11-11.jsonl").write_text(
        json.dumps({"t": "2026-11-11T23:00:00", "project": "deck", "user": "hi", "reply": "yo"}) + "\n"
        + json.dumps({"t": "2026-11-11T23:05:00", "project": "videosearch", "user": "hi", "reply": "yo"}) + "\n"
        + json.dumps({"t": "2026-11-11T12:00:00", "project": "newer-stale", "user": "hi", "reply": "yo"}) + "\n")
    line = [ln for ln in card(brain)["text"].splitlines() if ln.startswith("Last night")]
    assert line == ["Last night: you marked calm stale and talked about deck."]
    assert "Last night" not in card(brain, SAT_EVE)["text"]  # weekend card is short


# ---- stale-project buttons ----
def reply(brain, word, t=THU_EVE, monkeypatch=None):
    return meeting.kai_route(brain, word, None, TODAY)


@pytest.mark.parametrize("word,band,status_bit", [
    ("Revive", "active", "revived"), ("Park", "stale", "parked on purpose"),
    ("Done", "hard_completed", "done"), ("Kill", "hard_completed", "killed")])
def test_buttons_go_through_record(brain, monkeypatch, word, band, status_bit):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    evening.opening(brain, THU_EVE)
    assert evening.is_evening_turn(brain, word, TODAY)
    res = meeting.kai_route(brain, word, None, TODAY)
    assert res["actions"] == [] and res["choices"] == [] and res["note"]
    assert managers.load_manager(brain, "vault-logic", TODAY).band == band
    note = (brain / "projects" / "vault-logic.md").read_text()
    assert status_bit in note.split("**Status:**")[1].splitlines()[0]
    rows = [r for r in record.read_ledger(brain) if r["project"] == "vault-logic"]
    assert len(rows) == 1 and rows[0]["kind"] == "state" and word.lower() in rows[0]["quote"]
    assert (brain / "projects" / "vault-logic.md").exists()  # nothing is ever deleted
    assert not evening.is_evening_turn(brain, word, TODAY)  # answered: the button is spent
    assert meeting.walk_load(brain) is None


def test_kill_note_and_undo(brain, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    evening.opening(brain, THU_EVE)
    res = meeting.kai_route(brain, "kill", None, TODAY)
    assert "Nothing deleted" in res["note"]
    assert managers.load_manager(brain, "vault-logic", TODAY).band == "hard_completed"
    record.undo(brain, TODAY)
    assert "killed" not in (brain / "projects" / "vault-logic.md").read_text()


def test_parked_project_is_not_offered_again(brain, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    evening.opening(brain, THU_EVE)
    meeting.kai_route(brain, "Park", None, TODAY)
    assert card(brain)["stale"] == "newer-stale"


def test_button_needs_an_open_offer_and_no_walk(brain, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    assert not evening.is_evening_turn(brain, "Kill", TODAY)  # nothing offered yet
    evening.opening(brain, THU_EVE)
    monkeypatch.setenv("KAI_NOW", datetime(2026, 11, 13, 12, 0).isoformat())
    assert not evening.is_evening_turn(brain, "Kill", TODAY)  # offer is over 12 h old
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    meeting._walk_save(brain, {"phase": "stale", "queue": [["vault-logic", ""]], "pos": 0, "marked": 0,
                               "skipped": 0, "seen": [], "finished": False})
    assert not evening.is_evening_turn(brain, "Done", TODAY)  # the walk-through owns the word


def test_open_build_job_blocks_the_button(brain, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    evening.opening(brain, THU_EVE)
    from agentic_os import builds
    monkeypatch.setattr(builds, "open_jobs", lambda root, p: [type("J", (), {"request": "x", "status": "running"})()])
    res = meeting.kai_route(brain, "Done", None, TODAY)
    assert "build job" in res["note"] and res["choices"] == ["Revive", "Park", "Done", "Kill"]
    assert managers.load_manager(brain, "vault-logic", TODAY).band == "stale"


def test_whats_tonight_is_explicit(brain, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    evening.opening(brain, THU_EVE)
    for q in ("what's tonight", "What is tonight?", "tonight", "show me tonight's picks"):
        res = meeting.kai_route(brain, q, None, TODAY)
        assert "Tonight:" in res["note"] and res["choices"] and "inbox" in res
    assert evening.opening(brain, THU_EVE)["show"] is False  # the one showing was already used


# ---- the nudge ----
FRI_NIGHT = datetime(2026, 11, 13, 21, 30)


def sent_by(brain, t, **kw):
    out = []
    ok = evening.nudge(brain, t, lambda title, body: out.append((title, body)), kw.pop("room", lambda: False))
    return ok, out


def test_nudge_text_and_once(brain):
    ok, out = sent_by(brain, THU_EVE.replace(hour=21, minute=15))
    assert ok and out == [("Kai: tonight", "Three picks ready. Deck test is waiting.")]
    assert sent_by(brain, THU_EVE.replace(hour=22))[1] == []  # one a day


@pytest.mark.parametrize("t,expect", [
    (datetime(2026, 11, 12, 20, 59), False), (datetime(2026, 11, 12, 21, 0), True),
    (datetime(2026, 11, 12, 23, 30), True), (datetime(2026, 11, 12, 23, 31), False),
    (datetime(2026, 11, 14, 21, 30), False), (datetime(2026, 11, 15, 22, 0), False)])
def test_nudge_window_and_weekdays(brain, t, expect):
    assert sent_by(brain, t)[0] is expect


def test_nudge_gates(brain):
    assert sent_by(brain, THU_EVE.replace(hour=21), room=lambda: True)[1] == []  # room open
    (brain / "schedule.json").write_text(json.dumps({"nudge_enabled": False}))
    assert sent_by(brain, THU_EVE.replace(hour=21))[0] is False
    (brain / "schedule.json").write_text(json.dumps({"nudge_start": "22:00", "nudge_end": "22:30"}))
    assert sent_by(brain, THU_EVE.replace(hour=21))[0] is False
    assert sent_by(brain, THU_EVE.replace(hour=22, minute=10))[0] is True


def test_nudge_skipped_when_room_opened_today(brain):
    evening.opening(brain, THU_EVE)  # he opened it at 19:30
    assert sent_by(brain, THU_EVE.replace(hour=21, minute=30))[0] is False
    # and a chat log for today counts as opened too
    (brain / "roomlog").mkdir()
    (brain / "roomlog" / "2026-11-13.jsonl").write_text('{"t": "2026-11-13T20:00:00"}\n')
    assert sent_by(brain, FRI_NIGHT)[0] is False


def test_nudge_uses_the_inbox_ping_budget(brain):
    t = FRI_NIGHT
    for _ in range(3):
        assert inbox.register_ping(brain, t)
    assert inbox.ping_budget(brain, t) == 0
    assert sent_by(brain, t) == (False, [])
    assert json.loads((brain / "evening.json").read_text() if (brain / "evening.json").exists() else "{}").get("nudged") is None


def test_nudge_spends_one_ping_and_carries_inbox_items(brain):
    i1 = inbox.add(brain, "deck", "decide", "Merge?", {"A": "merge", "B": "keep"}, now=FRI_NIGHT)
    i2 = inbox.add(brain, "calm", "test", "Try it?", {"A": "ok"}, now=FRI_NIGHT)
    ok, out = sent_by(brain, FRI_NIGHT)
    assert ok and len(out) == 1
    assert out[0][0] == "Kai: tonight" and out[0][1].endswith("2 things need you.")
    assert inbox.ping_budget(brain, FRI_NIGHT) == 2
    assert inbox.batch_for_ping(brain, FRI_NIGHT) == []  # announced: the inbox ping adds nothing
    assert {i1, i2} <= set(inbox._ping_state(brain, inbox._night(FRI_NIGHT))["pinged"])


def test_scheduler_tick_one_notification_for_both(brain):
    inbox.add(brain, "deck", "decide", "Merge?", {"A": "merge", "B": "keep"}, now=FRI_NIGHT)
    sent = []
    notify = lambda t, b: sent.append(t)
    assert scheduler._evening_tick(brain, FRI_NIGHT, notify, lambda: False, lambda: True) is True
    assert scheduler._inbox_tick(brain, FRI_NIGHT, notify, lambda: False, lambda: True) == []
    assert sent == ["Kai: tonight"]
    assert scheduler._evening_tick(brain, FRI_NIGHT, notify, lambda: False, lambda: False) is False  # away


def test_no_nudge_without_picks(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_EVENING_STATE", str(tmp_path / "e.json"))
    monkeypatch.setenv("KAI_SCHEDULE_FILE", str(tmp_path / "s.json"))
    monkeypatch.setenv("KAI_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path / "log"))
    assert evening.nudge(tmp_path, FRI_NIGHT, lambda *a: pytest.fail("pinged"), lambda: False) is False


def test_schedule_file_created_with_defaults(brain):
    assert not (brain / "schedule.json").exists()
    s = evening.load_schedule(brain)
    assert s == evening.DEFAULT_SCHEDULE
    assert json.loads((brain / "schedule.json").read_text())["nudge_start"] == "21:00"


# ---- CLI ----
def test_cli_opening_json(brain, capsys, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    assert cli.main(["kai", "opening", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["show"] is True and d["variant"] == "weekday-evening"
    assert [p["project"] for p in d["picks"]] == ["exam-proj", "deck", "blockd"]
    assert d["choices"] == ["Revive", "Park", "Done", "Kill"] and d["stale"] == "vault-logic"
    assert set(d) >= {"text", "picks", "inbox", "choices", "inbox_count"}
    assert cli.main(["kai", "opening", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["show"] is False
    assert cli.main(["kai", "opening", "--json", "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["show"] is True


def test_cli_opening_includes_inbox_cards(brain, capsys, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    i = inbox.add(brain, "deck", "decide", "Merge?", {"A": "merge", "B": "keep"}, now=THU_EVE)
    cli.main(["kai", "opening", "--json"])
    d = json.loads(capsys.readouterr().out)
    assert d["inbox_count"] == 1 and d["inbox"][0]["id"] == i and "1 thing needs you." in d["text"]


def test_cli_button_makes_no_model_call(brain, capsys, monkeypatch):
    monkeypatch.setenv("KAI_NOW", THU_EVE.isoformat())
    cli.main(["kai", "opening", "--json"]); capsys.readouterr()

    class Boom:
        failures: list = []

        def complete(self, *a):
            raise AssertionError("model touched")

    monkeypatch.setattr(cli, "_LazyChain", lambda: Boom())
    assert cli.main(["managers", "kai", "--", "Kill"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "Nothing deleted" in out["note"]
    assert managers.load_manager(brain, "vault-logic", TODAY).band == "hard_completed"


def test_cli_error_never_traceback(brain, capsys, monkeypatch):
    monkeypatch.setattr(evening, "opening", lambda *a, **k: 1 / 0)
    assert cli.main(["kai", "opening", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["show"] is False and "ZeroDivisionError" in d["error"]
