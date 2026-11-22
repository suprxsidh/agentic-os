"""Part 5 of docs/superpowers/specs/2026-11-20-kai-stage1-reliability.md, written from the spec:
"The model returns, per step, the words of his sentence it covers. Code checks that the steps cover
the sentence, apart from filler. A gap means one escalation to the smart model, then a question."
The model and every tool are stubbed."""
import json
import stat

import pytest

from agentic_os import hands, hands_whatsapp, mac_apps


def reply(*steps, filler=(), covers=True):
    """steps: (tool, args, covers_text). covers=False builds an old-style reply with no covers/filler."""
    body = {"steps": [{"tool": t, "args": a, **({"covers": c} if covers else {})} for t, a, c in steps],
            "say": "", "actions_heard": sum(1 for t, _, _ in steps if t != "none")}
    if covers:
        body["filler"] = list(filler)
    return json.dumps(body)


OPEN = ("open_app", {"name": "Sonora"}, "open sonora")
CLOSE = ("close_app", {"name": "Arc"}, "close arc")
SENTENCE = "open sonora, close arc"
HALF = reply(OPEN)  # drops "close arc"
FULL = reply(OPEN, CLOSE)


class Model:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, tier, system, user):
        self.calls.append((tier, user))
        return self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    tn = stub / "terminal-notifier"
    tn.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/banner.log"\n')
    tn.chmod(tn.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    for v in ("HANDS_SOURCE", "HANDS_STUB_REPLY", "HANDS_FAST", "HANDS_SMART", "HANDS_LOG_DRY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    monkeypatch.setattr(hands_whatsapp, "CONTACTS_READER", lambda: [])
    monkeypatch.setattr(hands_whatsapp, "RUNNER", lambda *a, **k: pytest.fail("real tool"))
    ran = []
    for name in ("open_app", "close_app"):
        sch = hands.REGISTRY[name][0]
        monkeypatch.setitem(hands.REGISTRY, name, (sch, lambda a, n=name: ran.append((n, a["name"])) or "ok"))
    monkeypatch.setattr(hands, "_test_ran", ran, raising=False)
    return tmp_path


@pytest.fixture
def model(env, monkeypatch):
    def install(*replies):
        m = Model(*replies)
        monkeypatch.setattr(hands, "model_call", m)
        return m
    return install


@pytest.fixture
def ran(env):
    return hands._test_ran


def rows(tmp):
    p = tmp / "hands_log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


# 1. old-style reply: no check, no extra call
def test_old_style_reply_is_not_checked(env, model, ran):
    m = model(reply(OPEN, covers=False))
    assert hands.run("open sonora and also do something else entirely") == 0
    assert len(m.calls) == 1
    assert ran == [("open_app", "Sonora")]


def test_old_style_reply_parses_without_error():
    r = hands.parse_reply(reply(OPEN, covers=False))
    assert r["steps"][0]["tool"] == "open_app"


# 2. cheap drops a request: one escalation, smart reply runs
def test_gap_escalates_once_and_smart_steps_run(env, model, ran):
    m = model(HALF, FULL)
    assert hands.run(SENTENCE) == 0
    assert [t for t, _ in m.calls] == ["cheap", "smart"]
    assert ran == [("open_app", "Sonora"), ("close_app", "Arc")]


def test_gap_escalation_is_logged(env, model):
    model(HALF, FULL)
    hands.run(SENTENCE)
    assert any(r.get("escalated") for r in rows(env)), rows(env)


# 3. both tiers leave a gap: ask, nothing runs
def test_two_gaps_ask_and_run_nothing(env, model, ran, capsys):
    m = model(HALF, HALF)
    assert hands.run(SENTENCE) == 0
    assert len(m.calls) == 2
    assert ran == []
    out = capsys.readouterr().out
    assert "close" in out and "arc" in out and "?" in out
    assert hands.take_pending()  # the question waits for his answer


def test_two_gaps_ask_names_only_uncovered_words(env, model, capsys):
    model(HALF, HALF)
    hands.run(SENTENCE)
    out = capsys.readouterr().out.lower()
    assert "sonora" not in out


# 4. filler, 1-letter tokens, punctuation, casing are never a gap
@pytest.mark.parametrize("text,covers,filler", [
    ("please open sonora thanks", "open sonora", ["please", "thanks"]),
    ("open a sonora", "open sonora", []),
    ("open sonora - now", "open sonora now", []),
    ("OPEN Sonora", "open sonora", []),
    ("open sonora!!!", "open sonora", []),
    ("um, open sonora", "open sonora", ["Um"]),
])
def test_never_a_gap(env, model, ran, text, covers, filler):
    m = model(reply(("open_app", {"name": "Sonora"}, covers), filler=filler))
    hands.run(text)
    assert len(m.calls) == 1
    assert ran == [("open_app", "Sonora")]


def test_coverage_gap_helper_ignores_filler_short_tokens_case():
    r = hands.parse_reply(reply(("open_app", {"name": "Sonora"}, "open sonora"), filler=["PLEASE"]))
    assert hands.coverage_gap("Please, open Sonora a - x", r) == []


def test_coverage_gap_helper_names_the_gap():
    r = hands.parse_reply(HALF)
    assert hands.coverage_gap(SENTENCE, r) == ["close", "arc"]


# 5. false-gap risk
def test_punctuation_and_case_differences_are_not_a_gap(env, model, ran):
    m = model(reply(("open_app", {"name": "Sonora"}, "open the sonora")))
    hands.run("Open, the Sonora.")
    assert len(m.calls) == 1
    assert ran == [("open_app", "Sonora")]


def test_covers_with_words_not_in_sentence_does_not_crash(env, model, ran):
    m = model(reply(("open_app", {"name": "Sonora"}, "open sonora please quickly zzz qqq")))
    assert hands.run("open sonora") == 0
    assert len(m.calls) == 1
    assert ran == [("open_app", "Sonora")]


def test_empty_covers_string_does_not_crash(env, model):
    model(reply(("open_app", {"name": "Sonora"}, "")), FULL)
    assert hands.run("open sonora") == 0


# 6. WhatsApp rows: gap_count only, ask does not repeat contact or message
WA_TEXT = "message Priya Nair meet at the secret cafe and close arc"
WA = ("whatsapp_send", {"contact": "Priya Nair", "text": "meet at the secret cafe"},
      "message Priya Nair meet at the secret cafe")


def test_whatsapp_log_has_gap_count_not_words(env, model, ran, capsys):
    model(reply(WA), reply(WA))
    hands.run(WA_TEXT)
    log = (env / "hands_log.jsonl").read_text()
    assert "gap_words" not in log
    assert "Priya" not in log and "secret cafe" not in log
    assert any(r.get("gap_count", 0) >= 1 for r in rows(env)), rows(env)
    assert ran == []


def test_whatsapp_ask_repeats_no_contact_or_message(env, model, capsys):
    model(reply(WA), reply(WA))
    hands.run(WA_TEXT)
    out = capsys.readouterr().out.lower()
    assert "priya" not in out and "secret" not in out and "cafe" not in out
    assert "?" in out


def test_whatsapp_only_in_smart_tier_still_private(env, model, capsys):
    model(HALF, reply(WA))
    hands.run(WA_TEXT)
    log = (env / "hands_log.jsonl").read_text()
    out = capsys.readouterr().out.lower()
    assert "gap_words" not in log and "Priya" not in log and "secret cafe" not in log
    assert "priya" not in out and "secret" not in out


def test_non_whatsapp_row_may_log_gap_words(env, model):
    model(HALF, HALF)
    hands.run(SENTENCE)
    assert any(r.get("gap_count") == 2 for r in rows(env)), rows(env)


# 7. a pending question skips the check
def test_pending_skips_check(env, model, ran):
    hands.set_pending("Which app?")
    m = model(HALF)
    hands.run("sonora but also close arc")
    assert len(m.calls) == 1
    assert ran == [("open_app", "Sonora")]


# 8. dry run runs the check too
def test_dry_run_checks_and_escalates(env, model, ran):
    m = model(HALF, FULL)
    out = hands.dry_run(SENTENCE)
    assert [t for t, _ in m.calls] == ["cheap", "smart"]
    assert [s["tool"] for s in out["steps"]] == ["open_app", "close_app"]
    assert ran == []


def test_dry_run_two_gaps_gives_ask_and_no_steps(env, model, ran):
    m = model(HALF, HALF)
    out = hands.dry_run(SENTENCE)
    assert len(m.calls) == 2
    assert out["steps"] == [] and "arc" in out["ask"].lower()
    assert ran == []
