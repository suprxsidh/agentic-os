"""U3: the Mac re-sends cards that are still open when the phone app starts. No real build runs."""
from agentic_os import builds, phone_link

NOW = 1_800_000_000.0
ISO = "2026-11-27T10:00:00"


def _finished(**kw):
    base = dict(id="a1", project="proj", request="add dark mode", status="finished", model="sonnet",
                cap_usd=5.0, branch="kai/a1", worktree="/tmp/wt", pid=0, started=ISO, summary="did it",
                commits=1)
    base.update(kw)
    return builds.Job(**base)


def test_open_card_comes_back_with_same_id(tmp_path):
    builds.save_job(tmp_path, _finished())
    sent = builds.issue_cards(tmp_path, NOW)[0]
    again = builds.open_cards(tmp_path, NOW + 60)
    assert [c["id"] for c in again] == [sent["id"]]
    assert again[0]["kind"] == "build_ready" and again[0]["to"] == "proj"
    assert 0 < again[0]["ttl"] <= builds.card_ttl("build_ready")


def test_expired_used_and_answered_cards_do_not_come_back(tmp_path):
    builds.save_job(tmp_path, _finished())
    sent = builds.issue_cards(tmp_path, NOW)[0]
    assert builds.open_cards(tmp_path, NOW + builds.card_ttl("build_ready") + 1) == []
    cards = builds._load_cards(tmp_path)
    cards[sent["id"]]["used"] = True
    builds._save_cards(tmp_path, cards)
    assert builds.open_cards(tmp_path, NOW + 60) == []


def test_card_for_a_job_that_moved_on_does_not_come_back(tmp_path):
    job = _finished()
    builds.save_job(tmp_path, job)
    builds.issue_cards(tmp_path, NOW)
    job.status = "running"
    builds.save_job(tmp_path, job)
    assert builds.open_cards(tmp_path, NOW + 60) == []


def test_resend_sends_each_open_card_once_and_quietly(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _finished())
    builds.issue_cards(tmp_path, NOW)
    monkeypatch.setattr(phone_link, "brain_root", lambda: tmp_path)
    monkeypatch.setattr(phone_link.time, "time", lambda: NOW + 60)
    out = []
    monkeypatch.setattr(phone_link, "send", lambda msg, ttl=None: out.append((msg, ttl)))
    assert phone_link.resend_open_cards() == 1
    msg, ttl = out[0]
    assert msg["confirm"]["kind"] == "build_ready" and "ttl" not in msg["confirm"]
    assert msg["quiet"] is True and msg["spoken"] == ""
    assert ttl > 0
