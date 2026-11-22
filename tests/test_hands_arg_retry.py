"""Part 4 of docs/superpowers/specs/2026-11-20-kai-stage1-reliability.md, written from the spec:
"On an argument error, re-ask the model once with the error text. If it fails again, ask him one
short question. Never end on 'could not decide'."
The model and every outside command are stubbed."""
import json
import stat
import subprocess

import pytest

from agentic_os import hands, hands_store, hands_tools, hands_whatsapp, mac_apps

RETRY_MARK = "[A step had a bad argument"  # how hands._retry_user opens its note; any retry prompt has it


def reply(*steps, heard=None):
    n = sum(1 for t, _ in steps if t != "none") if heard is None else heard
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": "", "actions_heard": n})


OPEN = reply(("open_app", {"name": "Sonora"}))
NO_NAME = reply(("open_app", {}))  # parse-time error: "open_app: missing arg 'name'"
NO_NAME_ERR = "open_app: missing arg 'name'"
EVIL = reply(("open_app", {"name": "Evil Thing"}))  # runtime ArgError: not on the installed list
TWO = reply(("open_app", {"name": "Sonora"}), ("open_app", {"name": "Evil Thing"}))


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
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.delenv("HANDS_STUB_REPLY", raising=False)
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    opened = []

    def fake_open(argv, timeout=10):
        assert argv[:2] == ["open", "-a"], f"real tool call attempted: {argv!r}"
        opened.append(argv[2])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(hands_tools, "RUNNER", fake_open)
    monkeypatch.setattr(hands_tools._launcher, "wezterm_launch", lambda *a, **k: pytest.fail("real tool"))
    monkeypatch.setattr(hands_whatsapp, "CONTACTS_READER", lambda: [])
    monkeypatch.setattr(hands_whatsapp, "RUNNER", lambda *a, **k: pytest.fail("real tool"))
    monkeypatch.setattr(hands, "_test_opened", opened, raising=False)
    return tmp_path


class Model:
    """Replaces hands.model_call. Plays the replies in order; the last one repeats."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, tier, system, user):
        self.calls.append((tier, user))
        return self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]

    @property
    def retry_prompts(self):
        return [u for _, u in self.calls if RETRY_MARK in u]


@pytest.fixture
def model(env, monkeypatch):
    def install(*replies):
        m = Model(*replies)
        monkeypatch.setattr(hands, "model_call", m)
        return m
    return install


def rows(tmp):
    p = tmp / "hands_log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def banner_log(tmp):
    p = tmp / "banner.log"
    return p.read_text() if p.exists() else ""


# 1. parse-time bad argument: one retry with the exact error text
def test_parse_time_bad_arg_retry_succeeds_with_error_text(env, model, capsys):
    m = model(NO_NAME, OPEN)
    assert hands.run("open sonora") == 0
    assert len(m.calls) == 2
    assert NO_NAME_ERR in m.calls[1][1]  # the exact error string
    assert RETRY_MARK in m.calls[1][1] and "open sonora" in m.calls[1][1]
    assert hands._test_opened == ["Sonora"]
    assert "Did: open_app" in capsys.readouterr().out


# 2. retry also bad: one short question, never "could not decide"
def test_retry_also_bad_ends_in_one_question(env, model, capsys):
    m = model(NO_NAME)  # every call returns the same bad step
    assert hands.run("open sonora") == 0
    out = capsys.readouterr().out.strip()
    assert out.endswith("?") and len(out) < 200 and "\n" not in out
    assert "could not decide" not in (out + banner_log(env)).lower()
    pending = hands_store.take_pending()
    assert pending and pending.endswith("?")
    assert hands._test_opened == []
    # upper bound: first try, one retry, one smart escalation (which may not retry again)
    assert len(m.calls) <= 4, f"{len(m.calls)} model calls: {[t for t, _ in m.calls]}"
    print(f"MODEL_CALLS_PARSE_TIME={len(m.calls)}")


def test_never_could_not_decide_on_garbage_either(env, model, capsys):
    model("garbage")
    assert hands.run("do a thing") == 0
    assert "could not decide" not in capsys.readouterr().out.lower()


# 3. runtime ArgError at step 2: step 1 never reruns
def test_runtime_arg_error_retries_only_failed_and_later_steps(env, model, capsys):
    m = model(TWO, reply(("open_app", {"name": "Arc"})))
    assert hands.run("open sonora and thing") == 0
    assert len(m.calls) == 2
    assert "Evil Thing" in m.calls[1][1] and "not on the installed list" in m.calls[1][1]
    assert hands._test_opened == ["Sonora", "Arc"]  # Sonora once, then only the fixed step
    assert hands._test_opened.count("Sonora") == 1


def test_runtime_second_failure_says_already_ran(env, model, capsys):
    m = model(TWO, EVIL)
    assert hands.run("open sonora and thing") == 0
    out = capsys.readouterr().out
    assert hands._test_opened == ["Sonora"]
    assert "Already ran:" in out and "open_app" in out.split("Already ran:")[1]
    first = out.strip().splitlines()[0]
    assert first.split("Already ran:")[0].strip().endswith("?")
    assert "could not decide" not in out.lower()
    assert (hands_store.take_pending() or "").endswith("?")
    assert len(m.calls) == 2
    print(f"MODEL_CALLS_RUNTIME={len(m.calls)}")


# 4. never a loop
def test_runtime_at_most_one_retry_per_request(env, model):
    m = model(EVIL)  # every reply has the bad step
    assert hands.run("open the thing") == 0
    assert len(m.retry_prompts) <= 1
    assert len(m.calls) <= 2


def test_parse_time_at_most_one_retry_per_request(env, model):
    m = model(NO_NAME)
    hands.run("open sonora")
    assert len(m.retry_prompts) <= 1, f"{len(m.retry_prompts)} retry prompts"
    assert len(m.calls) <= 4


# 5. log row
def test_arg_retry_in_hands_log_row_parse_time(env, model):
    model(NO_NAME, OPEN)
    hands.run("open sonora")
    assert any("arg_retry" in r for r in rows(env)), rows(env)


def test_arg_retry_in_log_row_runtime(env, model):
    model(TWO, reply(("open_app", {"name": "Arc"})))
    hands.run("open sonora and thing")
    assert any("arg_retry" in r for r in rows(env)), rows(env)


def test_whatsapp_parse_error_logs_no_name_or_message(env, model):
    bad = reply(("whatsapp_send", {"contact": "Priya Nair", "text": "meet at the secret cafe", "x": 1}))
    model(bad, reply(("none", {})))
    hands.run("message Priya Nair meet at the secret cafe")
    log = (env / "hands_log.jsonl").read_text()
    assert "arg_retry" in log
    assert "Priya" not in log and "secret cafe" not in log


def test_whatsapp_runtime_arg_error_logs_no_name(env, model):
    bad = reply(("remember_name", {"alias": "bro", "contact": "Zorbax Quill"}))
    model(bad, bad)
    hands.run("remember that bro is the guy")
    log = (env / "hands_log.jsonl").read_text()
    assert "arg_retry" in log
    assert "Zorbax" not in log


# 6. environment errors do not retry
def test_plain_handserror_at_runtime_does_not_retry(env, model, monkeypatch, capsys):
    def boom(args):
        raise hands.HandsError("Sonora failed to start")
    monkeypatch.setitem(hands.REGISTRY, "open_app", (hands.REGISTRY["open_app"][0], boom))
    m = model(OPEN)
    hands.run("open sonora")
    assert len(m.calls) == 1 and not m.retry_prompts


def test_plain_handserror_at_parse_time_is_not_an_arg_retry(env, model):
    m = model(json.dumps({"steps": "nope", "actions_heard": 1}), OPEN)
    hands.run("open sonora")
    assert not m.retry_prompts  # escalation to smart is allowed, an error-text retry is not
    assert not any("arg_retry" in r for r in rows(env))


def test_arg_error_is_a_handserror_but_not_the_reverse():
    assert issubclass(hands.ArgError, hands.HandsError)
    assert not issubclass(hands.HandsError, hands.ArgError)


# 7. a pending confirm is never silently dropped
CONFIRM = {"number": "+91 99999 11111", "text": "see you at 6", "name": "Priya Nair"}


@pytest.mark.parametrize("bad_reply", ["garbage", NO_NAME])
def test_pending_confirm_survives_bad_model_reply(env, model, bad_reply):
    hands_store.set_pending("Send to Priya Nair: see you at 6?", payload=CONFIRM)
    model(bad_reply)
    hands.run("yes")
    assert hands_store.peek_payload() == CONFIRM, "the pending send was dropped by the new question"


def test_pending_confirm_survives_model_outage(env, monkeypatch):
    hands_store.set_pending("Send to Priya Nair: see you at 6?", payload=CONFIRM)
    monkeypatch.setattr(hands, "model_call", lambda *a: (_ for _ in ()).throw(hands.ProviderError("down")))
    assert hands.run("yes") == 1
    assert hands_store.peek_payload() == CONFIRM
