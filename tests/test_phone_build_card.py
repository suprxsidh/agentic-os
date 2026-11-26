"""A5: the phone cards for a build plan (Start or Drop) and a finished build (Ready or Not yet).

Only a signed confirm tap acts. Unknown ids, replays, expired and changed cards are refused. No real build runs."""
import time

import pytest

from agentic_os import builds, phone_link

NOW = 1_800_000_000.0
ISO = "2026-11-26T10:00:00"


def _job(**kw):
    base = dict(id="a1", project="proj", request="add dark mode", status="finished",
                model="sonnet", cap_usd=5.0, branch="kai/a1", worktree="/tmp/wt",
                pid=0, started=ISO, summary="did it")
    base.update(kw)
    return builds.Job(**base)


def _waiting(tmp_path, project="proj"):
    return builds.propose_job(tmp_path, project, "add dark mode", builds.CARD_PLAN, ISO)


def test_plan_text_is_fixed():
    assert builds.CARD_PLAN == "New branch, run tests, never pushed. Sonnet, $5 cap."


def test_waiting_plan_gets_one_start_card_with_the_fixed_plan(tmp_path):
    job = _waiting(tmp_path)
    cards = builds.issue_cards(tmp_path, NOW)
    assert len(cards) == 1
    c = cards[0]
    assert c["kind"] == "build_start" and c["to"] == "proj" and c["id"]
    assert builds.CARD_PLAN in c["text"] and "add dark mode" in c["text"]
    assert builds.issue_cards(tmp_path, NOW + 5) == []  # one card per plan, not one per drain
    assert job.id


def test_finished_build_gets_a_ready_card(tmp_path):
    builds.save_job(tmp_path, _job())
    c = builds.issue_cards(tmp_path, NOW)[0]
    assert c["kind"] == "build_ready" and c["to"] == "proj" and "did it" in c["text"]


def test_running_failed_and_ready_jobs_get_no_card(tmp_path):
    for i, s in enumerate(("running", "failed", "ready", "stopped")):
        builds.save_job(tmp_path, _job(id=f"j{i}", project=f"p{i}", status=s, pid=1))
    assert builds.issue_cards(tmp_path, NOW) == []


def test_start_tap_starts_the_waiting_plan_once(tmp_path, monkeypatch):
    _waiting(tmp_path)
    started = []
    monkeypatch.setattr(builds, "start_waiting",
                        lambda root, project, now, **k: started.append(project) or _job(status="running"))
    card = builds.issue_cards(tmp_path, NOW)[0]
    ok, line, say, spoken = builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + 1)
    assert ok and started == ["proj"] and "started" in line.lower()
    ok2, line2, *_ = builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + 2)  # replay
    assert not ok2 and started == ["proj"]


def test_drop_tap_drops_the_plan(tmp_path):
    _waiting(tmp_path)
    card = builds.issue_cards(tmp_path, NOW)[0]
    ok, line, say, spoken = builds.answer_card(tmp_path, card["id"], "no", ISO, NOW + 1)
    assert ok and builds.waiting_jobs(tmp_path) == []
    assert not builds.answer_card(tmp_path, card["id"], "no", ISO, NOW + 2)[0]


def test_start_refusal_keeps_the_plan_and_says_why(tmp_path, monkeypatch):
    _waiting(tmp_path)

    def boom(*a, **k):
        raise PermissionError("proj is a work project; Kai does not build it")
    monkeypatch.setattr(builds, "start_waiting", boom)
    card = builds.issue_cards(tmp_path, NOW)[0]
    ok, line, say, spoken = builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + 1)
    assert not ok and "work project" in line
    assert len(builds.waiting_jobs(tmp_path)) == 1


def test_unknown_id_is_refused(tmp_path):
    assert not builds.has_card(tmp_path, "deadbeef")
    ok, line, *_ = builds.answer_card(tmp_path, "deadbeef", "yes", ISO, NOW)
    assert not ok and "old" in line.lower()


def test_expired_card_is_refused_and_nothing_starts(tmp_path, monkeypatch):
    _waiting(tmp_path)
    monkeypatch.setattr(builds, "start_waiting", lambda *a, **k: pytest.fail("started"))
    card = builds.issue_cards(tmp_path, NOW)[0]
    ok, line, *_ = builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + builds.CARD_TTL_S + 1)
    assert not ok and "old" in line.lower()


def test_card_for_a_replaced_plan_is_refused(tmp_path, monkeypatch):
    _waiting(tmp_path)
    monkeypatch.setattr(builds, "start_waiting", lambda *a, **k: pytest.fail("started"))
    old = builds.issue_cards(tmp_path, NOW)[0]
    builds.propose_job(tmp_path, "proj", "other change", builds.CARD_PLAN, ISO)  # replaces the first plan
    ok, line, *_ = builds.answer_card(tmp_path, old["id"], "yes", ISO, NOW + 1)
    assert not ok and "changed" in line.lower()


def test_ready_tap_marks_ready_and_replay_is_refused(tmp_path):
    builds.save_job(tmp_path, _job())
    card = builds.issue_cards(tmp_path, NOW)[0]
    ok, line, say, spoken = builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + 1)
    assert ok and builds.list_jobs(tmp_path, "proj")[0].status == "ready"
    assert not builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + 2)[0]


def test_not_yet_leaves_the_job_finished_and_does_not_ask_again(tmp_path):
    builds.save_job(tmp_path, _job())
    card = builds.issue_cards(tmp_path, NOW)[0]
    ok, *_ = builds.answer_card(tmp_path, card["id"], "no", ISO, NOW + 1)
    assert ok and builds.list_jobs(tmp_path, "proj")[0].status == "finished"
    assert builds.issue_cards(tmp_path, NOW + 10) == []
    assert builds.open_jobs(tmp_path, "proj")  # still open: "done" stays refused


def test_ready_card_for_a_job_that_is_no_longer_finished_is_refused(tmp_path):
    builds.save_job(tmp_path, _job())
    card = builds.issue_cards(tmp_path, NOW)[0]
    builds.save_job(tmp_path, _job(status="stopped"))
    ok, *_ = builds.answer_card(tmp_path, card["id"], "yes", ISO, NOW + 1)
    assert not ok


def test_done_is_still_refused_before_ready(tmp_path):
    builds.save_job(tmp_path, _job())
    assert builds.open_jobs(tmp_path, "proj")  # the rule that blocks "done"


def test_spoken_lines_are_short(tmp_path):
    _waiting(tmp_path)
    card = builds.issue_cards(tmp_path, NOW)[0]
    q = builds.card_question(card)
    assert q.endswith("?") and len(q.split()) <= 12
    ok, line, say, spoken = builds.answer_card(tmp_path, card["id"], "no", ISO, NOW + 1)
    assert spoken and len(spoken.split()) <= 12


# ---- phone_link glue: drain sends the cards, a signed confirm tap answers them ----
def _drain(monkeypatch, tmp_path, msgs):
    sent = []
    monkeypatch.setattr(phone_link, "brain_root", lambda: tmp_path)
    monkeypatch.setattr(phone_link, "_paired", lambda: {"last_seen_seq": 0, "pair_id": "p"})
    monkeypatch.setattr(phone_link, "_save_pair", lambda p: None)
    envs = [{"seq": i + 1, "expires": time.time() + 30} for i in range(len(msgs))]
    monkeypatch.setattr(phone_link, "_poll", lambda pair, last, wait: envs)
    monkeypatch.setattr(phone_link, "verify_envelope", lambda pair, env: True)
    it = iter(msgs)
    monkeypatch.setattr(phone_link, "open_envelope", lambda pair, env: next(it))
    monkeypatch.setattr(phone_link, "_ack", lambda pair, upto: None)
    monkeypatch.setattr(phone_link, "retry_pending_revoke", lambda: False)
    monkeypatch.setattr(phone_link, "log_event", lambda *a, **f: None)
    monkeypatch.setattr(phone_link, "send", lambda m, ttl=0, private=False: sent.append(m) or 9)
    phone_link._drain_locked(0, tapper=lambda *a: (False, "That card is old.", "old card", False, None, None))
    return sent


def test_drain_sends_a_start_card_once(monkeypatch, tmp_path):
    _waiting(tmp_path)
    sent = _drain(monkeypatch, tmp_path, [])
    cards = [m for m in sent if m.get("confirm")]
    assert len(cards) == 1 and cards[0]["confirm"]["kind"] == "build_start"
    assert cards[0]["spoken"].endswith("?")
    assert [m for m in _drain(monkeypatch, tmp_path, []) if m.get("confirm")] == []


def test_failed_send_does_not_burn_the_card(monkeypatch, tmp_path):
    _waiting(tmp_path)
    monkeypatch.setattr(phone_link, "brain_root", lambda: tmp_path)
    monkeypatch.setattr(phone_link, "send", lambda *a, **k: (_ for _ in ()).throw(phone_link.PhoneError("down")))
    phone_link.send_build_cards()
    sent = _drain(monkeypatch, tmp_path, [])
    assert len([m for m in sent if m.get("confirm")]) == 1


def test_signed_tap_drops_the_plan_and_unknown_id_is_refused(monkeypatch, tmp_path):
    _waiting(tmp_path)
    card = [m for m in _drain(monkeypatch, tmp_path, []) if m.get("confirm")][0]["confirm"]
    sent = _drain(monkeypatch, tmp_path, [
        {"type": "confirm", "tap": True, "id": "deadbeef", "answer": "yes"},
        {"type": "confirm", "tap": False, "id": card["id"], "answer": "no"},
        {"type": "confirm", "tap": True, "id": card["id"], "answer": "no"}])
    assert builds.waiting_jobs(tmp_path) == [] and [m["ok"] for m in sent if m.get("type") == "reply"][-1] is True
    assert [m["ok"] for m in sent if m.get("type") == "reply"][:2] == [False, False]
