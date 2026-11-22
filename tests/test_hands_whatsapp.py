"""Tests for Kai WhatsApp send, build blocks 1-3 of docs/superpowers/specs/2026-11-18-kai-whatsapp-design.md.

INTERFACE CONTRACT (the coder implements exactly this)

hands_store.py (edit):
  set_pending(question, now=None, payload=None)
      payload is an optional dict stored in the pending file next to question and asked_at.
      Question-only calls behave exactly as before.
  take_pending_full(now=None) -> (question, asked_at) | None
      Unchanged result. NEW: if the file holds a payload, the payload (and asked_at) stay on disk
      after this call, so a later take_pending_payload still finds it. The question is dropped.
      A file without payload is cleared as before.
  take_pending_payload(now=None) -> dict | None
      Returns the payload if the file is under 120 s old (PENDING_TTL_S, 120 itself still valid),
      and always clears the file. Returns None for: no file, no payload, expired.
  Existing get_alias/set_alias unchanged. An alias value is a str (one full contact name) or a
  list[str] (several people share the alias: always ask).

hands_whatsapp.py (new module; must NOT import hands.py):
  CONTACTS_READER: callable () -> list[dict]; tests replace it. Row shape:
      {"name": "Rahul Sharma", "nickname": "Bunty" | "", "phones": [{"label": "mobile", "value": "+91 98765 43210"}]}
      A phone counts as mobile when label.lower() is "mobile" or "iphone".
  RUNNER(argv, timeout=10) -> subprocess.CompletedProcess   (same shape as hands_tools.RUNNER)
  SLEEP(seconds), CLOCK() -> float monotonic seconds        (tests replace all three)
  whatsapp_send(args: {"contact": str, "text": str}) -> str
      Never sends. Resolves the contact, saves payload {"number": <phone value exactly as in
      Contacts>, "text": text, "name": <full name>} with set_pending(question, payload=...),
      and returns the question "Send to <Full Name>: <text>?".
      When it must ask (several matches, who is X, two mobiles, no number, shared alias) it calls
      set_pending(question, payload={"text": text, "alias": <contact as spoken>}) (no "number" key)
      and raises HandsError whose message contains the question.
      Questions: "Rahul Sharma or Rahul Verma?" | "Who is Bunty?" | "No number for Rahul ..." (starts
      with that) | for two mobiles a question holding the full name and both numbers.
      Follow-up: if a saved payload with "alias" and "text" exists (survives take_pending_full),
      the new call resolves args["contact"] as the answer and uses the SAVED text.
      After "Who is X?" the resolved full name is saved with set_alias(<alias lower>, <full name>).
      Resolution order: alias file, exact full name (case-insensitive), nickname,
      single first-name match, several matches -> ask, none -> "Who is X?".
  confirm(args: {"answer": str}) -> str
      "yes" (case/space-insensitive) with a saved number payload: sends exactly that number+text
      and returns a string containing "Sent to <Full Name>". Anything else, or no/expired/ask-only
      payload: sends nothing, never raises, returns a string containing "nothing sent"
      (case-insensitive). The payload is consumed either way.
  Send mechanics: RUNNER(["open", "whatsapp://send?phone=<digits only>&text=<urllib.parse.quote(text, safe='')>"]).
      Then poll up to 5 s (CLOCK/SLEEP) for WhatsApp frontmost via RUNNER(["osascript", "-e", script])
      where script contains the word "frontmost" and stdout.strip() == "WhatsApp".
      Then RUNNER(["osascript", "-e", script]) where script contains "System Events" and "key code 36".
      Press fails (rc != 0): confirm returns a string containing "Typed, press Return yourself".
      Not frontmost after 5 s: raise HandsError mentioning "WhatsApp", no press, no second open.
  Log: appends to the HANDS_LOG file one JSON row per send attempt with keys "name" (full name) and
      "text_len" (int). No row from this module may hold the text or the number.
      (Note for block 4: hands._log writes the spoken text; that row must be fixed for whatsapp_send.)

hands.py (edit): REGISTRY["whatsapp_send"] = ({"contact": (str, True), "text": (str, True)}, <handler>),
  REGISTRY["confirm"] = ({"answer": (str, True)}, <handler>).
"""
import json
import subprocess
import time
from urllib.parse import quote

import re

import pytest

from agentic_os import hands_trace, hands, hands_store, hands_tools, mac_apps
from agentic_os import hands_whatsapp as wa
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "arc_sidebar_synthetic.json"

SHARMA = {"name": "Rahul Sharma", "nickname": "", "phones": [{"label": "mobile", "value": "+91 98765 43210"}]}
VERMA = {"name": "Rahul Verma", "nickname": "", "phones": [{"label": "mobile", "value": "+91 91111 22222"}]}
PRIYA = {"name": "Priya Nair", "nickname": "Pri", "phones": [{"label": "mobile", "value": "+91 90000 11111"}]}
BUNTY = {"name": "Amit Gupta", "nickname": "Bunty", "phones": [{"label": "iPhone", "value": "+91 93333 44444"}]}
SUPRA = {"name": "Suprasidh", "nickname": "", "phones": [{"label": "mobile", "value": "+91 94444 55555"}]}
ALL = [SHARMA, VERMA, PRIYA, BUNTY, SUPRA]
TEXT = "I'm late & sorry"
URL_TEXT = quote(TEXT, safe="")


class Runner:
    """Fake for hands_whatsapp.RUNNER with a fake clock. Records every argv."""

    def __init__(self):
        self.t = 0.0
        self.calls = []
        self.ready_at = 0.0       # WhatsApp becomes frontmost at this clock time (None: never)
        self.press_rc = 0
        self.slept = 0.0

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.slept += s

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        out, rc, err = "", 0, ""
        if argv[0] == "osascript":
            script = argv[2]
            if "frontmost" in script:
                out = "WhatsApp\n" if self.ready_at is not None and self.t >= self.ready_at else "Finder\n"
            elif "key code 36" in script or "keystroke return" in script:
                rc = self.press_rc
                err = "osascript is not allowed assistive access" if rc else ""
        return subprocess.CompletedProcess(argv, rc, out, err)

    def opens(self):
        return [c for c in self.calls if c[0] == "open"]

    def presses(self):
        return [c for c in self.calls if c[0] == "osascript" and "System Events" in c[2]
                and ("key code 36" in c[2] or "keystroke return" in c[2])]


@pytest.fixture(autouse=True)
def no_real_tools(monkeypatch):
    """No test may run a real open, osascript or subprocess."""
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(wa, "RUNNER", no_real)
    monkeypatch.setattr(wa, "SLEEP", no_real)
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(wa, "CONTACTS_READER", no_real)
    monkeypatch.setattr(subprocess, "run", no_real)
    monkeypatch.setattr(subprocess, "Popen", no_real)


def test_guard_blocks_real_open_and_osascript():
    for argv in (["open", "whatsapp://send?phone=1"], ["osascript", "-e", "x"]):
        with pytest.raises(AssertionError, match="real tool call"):
            wa.RUNNER(argv, 5)
    with pytest.raises(AssertionError, match="real tool call"):
        subprocess.run(["open", "-a", "WhatsApp"])
    with pytest.raises(AssertionError, match="real tool call"):
        wa.CONTACTS_READER()


@pytest.fixture
def env(tmp_path, monkeypatch):
    r = Runner()
    monkeypatch.setattr(wa, "RUNNER", r)
    monkeypatch.setattr(wa, "SLEEP", r.sleep)
    monkeypatch.setattr(wa, "CLOCK", r.clock)
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(c) for c in ALL])
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    r.tmp = tmp_path
    return r


def set_contacts(monkeypatch, *contacts):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(c) for c in contacts])


def send(contact, text=TEXT):
    return wa.whatsapp_send({"contact": contact, "text": text})


def pending_payload():
    """Peek at the payload on disk without consuming it."""
    return json.loads(Path(hands_store._kai_file("HANDS_PENDING_FILE", "x")).read_text()).get("payload")


# ---- block 1: pending payload ----
def test_pending_holds_payload_next_to_question(env):
    pl = {"number": "+91 1", "text": "hi", "name": "A B"}
    hands_store.set_pending("Send to A B: hi?", now=1000.0, payload=pl)
    raw = json.loads(Path(hands_store._kai_file("HANDS_PENDING_FILE", "x")).read_text())
    assert raw["question"] == "Send to A B: hi?" and raw["payload"] == pl and raw["asked_at"] == 1000.0
    assert hands_store.take_pending_payload(now=1050.0) == pl


def test_payload_expires_after_120s(env):
    pl = {"number": "1", "text": "hi", "name": "A"}
    hands_store.set_pending("q", now=1000.0, payload=pl)
    assert hands_store.take_pending_payload(now=1121.0) is None
    hands_store.set_pending("q", now=1000.0, payload=pl)
    assert hands_store.take_pending_payload(now=1120.0) == pl  # 120 s itself still counts


def test_take_payload_clears_file(env):
    hands_store.set_pending("q", now=1000.0, payload={"number": "1", "text": "t", "name": "A"})
    assert hands_store.take_pending_payload(now=1001.0) is not None
    assert hands_store.take_pending_payload(now=1001.0) is None


def test_question_only_pending_unchanged(env):
    hands_store.set_pending("Which mail?", now=1000.0)
    assert hands_store.take_pending_payload(now=1001.0) is None
    hands_store.set_pending("Which mail?", now=1000.0)
    assert hands_store.take_pending_full(now=1001.0) == ("Which mail?", 1000.0)
    assert hands_store.take_pending_full(now=1001.0) is None
    hands_store.set_pending("Which mail?", now=1000.0)
    assert hands_store.take_pending(now=1200.0) is None


def test_take_pending_full_keeps_payload_for_confirm(env):
    pl = {"number": "1", "text": "t", "name": "A"}
    hands_store.set_pending("Send to A: t?", now=1000.0, payload=pl)
    assert hands_store.take_pending_full(now=1010.0) == ("Send to A: t?", 1000.0)
    assert hands_store.take_pending_payload(now=1020.0) == pl


# ---- block 1/2: registry and tools ----
def test_registry_has_tools_with_schemas():
    assert hands.REGISTRY["whatsapp_send"][0] == {"contact": (str, True), "text": (str, True)}
    assert hands.REGISTRY["confirm"][0] == {"answer": (str, True)}
    assert callable(hands.REGISTRY["whatsapp_send"][1]) and callable(hands.REGISTRY["confirm"][1])


def test_parse_reply_accepts_new_tools():
    raw = json.dumps({"steps": [{"tool": "whatsapp_send", "args": {"contact": "Rahul", "text": "hi"}}],
                      "actions_heard": 1})
    assert hands.parse_reply(raw)["steps"][0]["tool"] == "whatsapp_send"
    raw = json.dumps({"steps": [{"tool": "confirm", "args": {"answer": "yes"}}], "actions_heard": 1})
    assert hands.parse_reply(raw)["steps"][0]["tool"] == "confirm"


def test_whatsapp_send_never_sends(env):
    out = send("Priya Nair")
    assert out == f"Send to Priya Nair: {TEXT}?"
    assert env.calls == []
    payload = hands_store.take_pending_payload()
    assert re.fullmatch(r"[0-9a-f]{8}", payload.pop("id"))  # the phone card carries this id
    assert payload == {"number": "+91 90000 11111", "text": TEXT, "name": "Priya Nair"}


def test_confirm_yes_sends_exactly_saved_number_and_text(env):
    send("Priya Nair")
    out = wa.confirm({"answer": "yes"})
    assert "Pressed Return for Priya Nair, not confirmed" in out  # the test env cannot read the message list
    assert env.opens() == [["open", f"whatsapp://send?phone=919000011111&text={URL_TEXT}"]]
    assert len(env.presses()) == 1


def test_confirm_yes_is_case_and_space_insensitive(env):
    send("Priya Nair")
    assert "Priya Nair" in wa.confirm({"answer": " Yes "})  # Return pressed; list unreadable


@pytest.mark.parametrize("answer", ["no", "banana", "", "maybe yes later"])
def test_confirm_not_yes_sends_nothing_and_drops(env, answer):
    send("Priya Nair")
    out = wa.confirm({"answer": answer})
    assert "nothing sent" in out.lower()
    assert env.calls == []
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()  # payload was dropped
    assert env.calls == []


def test_confirm_without_payload_sends_nothing(env):
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()
    assert env.calls == []


def test_confirm_expired_sends_nothing(env):
    hands_store.set_pending("Send to Priya Nair: hi?", now=time.time() - 200,
                            payload={"number": "+91 90000 11111", "text": "hi", "name": "Priya Nair"})
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()
    assert env.calls == []


def test_confirm_after_ask_only_payload_sends_nothing(env):
    with pytest.raises(hands.HandsError):
        send("Bunty Unknown")
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()
    assert env.calls == []


def test_confirm_yes_twice_sends_once(env):
    send("Priya Nair")
    wa.confirm({"answer": "yes"})
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()
    assert len(env.opens()) == 1


def test_confirm_ignores_extra_number_or_text_args(env):
    send("Priya Nair")
    try:
        wa.confirm({"answer": "yes", "number": "999", "text": "evil"})
    except hands.HandsError:
        pass  # rejecting extra keys is fine too
    assert all("999" not in c[1] and "evil" not in c[1] for c in env.opens())


# ---- block 2: contact resolver, one test per spec row ----
def test_resolve_alias_file_hit(env):
    hands_store.set_alias("bro", "Rahul Verma")
    assert send("bro") == f"Send to Rahul Verma: {TEXT}?"
    assert hands_store.take_pending_payload()["number"] == "+91 91111 22222"


def test_resolve_alias_is_case_insensitive(env):
    hands_store.set_alias("bro", "Rahul Verma")
    assert send("BRO").startswith("Send to Rahul Verma:")


def test_resolve_exact_full_name(env):
    assert send("rahul sharma").startswith("Send to Rahul Sharma:")


def test_resolve_exact_full_name_beats_first_name_matches(env):
    assert send("Rahul Verma").startswith("Send to Rahul Verma:")


def test_resolve_nickname_field(env):
    out = send("bunty")
    assert out == f"Send to Amit Gupta: {TEXT}?"
    assert hands_store.take_pending_payload()["number"] == "+91 93333 44444"


def test_resolve_single_first_name_names_full_name(env):
    assert send("Priya") == f"Send to Priya Nair: {TEXT}?"


def test_resolve_several_matches_asks_a_or_b(env):
    with pytest.raises(hands.HandsError, match="Rahul Sharma or Rahul Verma\\?"):
        send("Rahul")
    assert env.calls == []
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()
    assert env.calls == []


def test_several_matches_question_is_saved_and_answer_resolves(env):
    with pytest.raises(hands.HandsError):
        send("Rahul")
    q, _ = hands_store.take_pending_full()
    assert q == "Rahul Sharma or Rahul Verma?"
    assert send("Rahul Verma", "") == f"Send to Rahul Verma: {TEXT}?"  # saved text is used


def test_resolve_no_match_asks_who_is(env):
    with pytest.raises(hands.HandsError, match="Who is Zorblax\\?"):
        send("Zorblax")
    assert env.calls == []
    assert hands_store.take_pending_full()[0] == "Who is Zorblax?"


def test_who_is_answer_saves_alias_and_confirms(env):
    with pytest.raises(hands.HandsError):
        send("Zorblax", "call me")
    hands_store.take_pending_full()  # what hands.run does before the model call
    assert send("Priya Nair", "") == "Send to Priya Nair: call me?"
    assert hands_store.get_alias("zorblax") == "Priya Nair"
    assert hands_store.take_pending_payload()["number"] == "+91 90000 11111"


def test_many_aliases_for_one_person(env):
    for alias in ("Zorblax", "Bro"):
        with pytest.raises(hands.HandsError):
            send(alias)
        send("Priya Nair", "")
        hands_store.take_pending_payload()
    assert hands_store.get_alias("zorblax") == "Priya Nair" and hands_store.get_alias("bro") == "Priya Nair"
    assert send("bro").startswith("Send to Priya Nair:")


def test_alias_shared_by_two_people_asks_again(env):
    path = hands_store._kai_file("HANDS_ALIAS_FILE", "x")
    path.write_text(json.dumps({"bunty": ["Rahul Sharma", "Rahul Verma"]}))
    with pytest.raises(hands.HandsError, match="Rahul Sharma or Rahul Verma\\?"):
        send("Bunty")
    with pytest.raises(hands.HandsError, match="Rahul Sharma or Rahul Verma\\?"):  # asks every time
        send("Bunty")
    assert env.calls == []


def test_several_numbers_picks_mobile(env, monkeypatch):
    set_contacts(monkeypatch, {"name": "Neha Rao", "nickname": "", "phones": [
        {"label": "home", "value": "+91 80 1111 1111"}, {"label": "work", "value": "+91 80 2222 2222"},
        {"label": "mobile", "value": "+91 97777 88888"}]})
    assert send("Neha") == f"Send to Neha Rao: {TEXT}?"
    assert hands_store.take_pending_payload()["number"] == "+91 97777 88888"


def test_two_mobiles_asks(env, monkeypatch):
    set_contacts(monkeypatch, {"name": "Neha Rao", "nickname": "", "phones": [
        {"label": "mobile", "value": "+91 97777 88888"}, {"label": "iPhone", "value": "+91 96666 77777"}]})
    with pytest.raises(hands.HandsError) as exc:
        send("Neha")
    msg = str(exc.value)
    assert "Neha Rao" in msg and "97777 88888" in msg and "96666 77777" in msg
    assert env.calls == []
    assert hands_store.take_pending_payload().get("number") is None  # nothing sendable yet


def test_no_number_asks(env, monkeypatch):
    set_contacts(monkeypatch, {"name": "Rahul Sharma", "nickname": "", "phones": []})
    with pytest.raises(hands.HandsError, match="No number for Rahul"):
        send("Rahul")
    assert env.calls == []
    assert hands_store.take_pending_full()[0].startswith("No number for Rahul")


def test_contacts_reader_called_each_time_no_stale_cache(env, monkeypatch):
    send("Priya Nair")
    set_contacts(monkeypatch, VERMA)
    with pytest.raises(hands.HandsError, match="Who is Priya Nair"):
        send("Priya Nair")


# ---- block 3: send mechanics ----
def test_send_order_open_then_wait_then_return(env):
    send("Priya Nair")
    wa.confirm({"answer": "yes"})
    kinds = []
    for c in env.calls:
        if c[0] == "open":
            kinds.append("open")
        elif "frontmost" in c[2]:
            kinds.append("check")
        elif "key code 36" in c[2] or "keystroke return" in c[2]:
            kinds.append("press")
    kinds = kinds[kinds.index("open"):]  # one look at the front app comes first (to give the screen back after)
    assert kinds[0] == "open" and kinds[-1] == "press" and "check" in kinds[1:-1]
    assert kinds.count("open") == 1 and kinds.count("press") == 1
    assert "System Events" in env.presses()[0][2]


def test_url_is_digits_only_and_url_encoded(env):
    send("Priya Nair", "a b&c=d/é?")
    wa.confirm({"answer": "yes"})
    url = env.opens()[0][1]
    assert url == f"whatsapp://send?phone=919000011111&text={quote('a b&c=d/é?', safe='')}"
    assert "+" not in url.split("phone=")[1].split("&")[0]
    assert " " not in url and "\n" not in url


def test_waits_for_whatsapp_up_to_5s_then_presses(env):
    env.ready_at = 3.0
    send("Priya Nair")
    out = wa.confirm({"answer": "yes"})
    assert "Pressed Return for Priya Nair, not confirmed" in out  # the test env cannot read the message list
    assert 3.0 <= env.t <= 5.0
    assert len(env.presses()) == 1


def test_whatsapp_not_ready_in_5s_named_error_no_retry(env):
    env.ready_at = None
    send("Priya Nair")
    with pytest.raises(hands.HandsError, match="WhatsApp"):
        wa.confirm({"answer": "yes"})
    assert 5.0 <= env.t <= 6.5
    assert len(env.opens()) == 1 and env.presses() == []
    assert "nothing sent" in wa.confirm({"answer": "yes"}).lower()  # no retry from saved payload
    assert len(env.opens()) == 1


def test_accessibility_blocked_says_typed_press_return(env):
    env.press_rc = 1
    send("Priya Nair")
    out = wa.confirm({"answer": "yes"})
    assert "Typed, press Return yourself" in out
    assert "Sent to" not in out
    assert len(env.presses()) == 1  # tried once, no retry


# ---- privacy ----
def test_log_holds_name_and_length_never_text_or_number(env):
    secret = "my secret plan"
    send("Priya Nair", secret)
    wa.confirm({"answer": "yes"})
    raw = (env.tmp / "hands_log.jsonl").read_text()
    rows = [json.loads(line) for line in raw.splitlines()]
    assert rows and any(r.get("name") == hands_trace.name_id("Priya Nair") and r.get("text_len") == len(secret) for r in rows)
    assert secret not in raw and "90000" not in raw and "919000011111" not in raw


def test_log_not_written_with_text_when_send_fails(env):
    env.ready_at = None
    send("Priya Nair", "private words")
    with pytest.raises(hands.HandsError):
        wa.confirm({"answer": "yes"})
    log = env.tmp / "hands_log.jsonl"
    raw = log.read_text() if log.exists() else ""
    assert "private words" not in raw and "90000" not in raw


# ---- integration: hands.run with stubbed model ----
def reply(tool, args):
    return json.dumps({"steps": [{"tool": tool, "args": args}], "say": "", "actions_heard": 1})


def test_run_two_step_flow_end_to_end(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_ARC_SIDEBAR", str(FIXTURE))
    monkeypatch.setenv("HANDS_PROJECT_ROOTS", str(env.tmp / "proj"))
    monkeypatch.setenv("KAI_STUB_BIN", str(env.tmp))  # no terminal-notifier there: no banner
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora"])
    monkeypatch.setenv("HANDS_STUB_REPLY", reply("whatsapp_send", {"contact": "Priya", "text": "hello"}))
    assert hands.run("message priya saying hello") == 0
    out = capsys.readouterr().out
    assert "hello" not in out and "Priya" not in out and "[hidden]" in out  # stdout lands in a log file
    assert env.calls == []
    monkeypatch.setenv("HANDS_STUB_REPLY", reply("confirm", {"answer": "yes"}))
    assert hands.run("yes") == 0
    out = capsys.readouterr().out
    assert "Priya" not in out and "[hidden]" in out  # the result line is redacted too
    assert env.opens() == [["open", "whatsapp://send?phone=919000011111&text=hello"]]
