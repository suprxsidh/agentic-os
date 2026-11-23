import json
from datetime import date

from agentic_os.brief import run_brief
from agentic_os.loops import Loop, read_loops, write_loops
from agentic_os.noticer import Finding

TODAY = date(2026, 7, 12)
GOOD_REPLY = (
    "- vyoma has sat 5 days with Rahul waiting — that's the one to open tonight\n"
    "- the work key dies in 19 days; canary the free providers this week\n"
    "- Recommendation: 45 minutes on vyoma's API schema before anything shiny"
)


class FakeChain:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, messages))
        return self.reply


def _setup(tmp_path, monkeypatch, notifications):
    brain = tmp_path / "brain"
    (brain / "kai").mkdir(parents=True)
    (brain / "kai" / "persona.md").write_text("You are Kai. Be opinionated.")
    monkeypatch.setattr("agentic_os.brief.send_notification", lambda t, b: notifications.append((t, b)))
    monkeypatch.setattr("agentic_os.brief.maybe_commit", lambda *a, **k: None)
    state = tmp_path / "state"
    state.mkdir()
    # Initialize with one loop so chain gets called in tests
    write_loops(brain, [Loop("some-key", "some text")])
    return brain, state


def test_happy_path(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)
    write_loops(brain, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    chain = FakeChain(GOOD_REPLY)
    findings = [Finding("proj-vyoma", "vyoma untouched 5 days", 10.0)]

    text = run_brief(chain, brain, state, findings, TODAY)

    assert text == GOOD_REPLY
    assert chain.calls[0][0] == "cheap"
    assert "You are Kai." in chain.calls[0][1]          # persona in system prompt
    assert "vyoma untouched 5 days" in chain.calls[0][2][-1].content  # findings in user msg
    latest = json.loads((state / "latest_brief.json").read_text())
    assert latest == {"date": TODAY.isoformat(), "text": GOOD_REPLY}
    assert json.loads((state / "brief_status.json").read_text())["outcome"] == "written"
    assert notifications and notifications[0][0] == "Kai"
    loop = read_loops(brain)[0]
    assert loop.surfaced == TODAY and loop.count == 1


def test_non_bullet_reply_is_rejected(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)
    text = run_brief(FakeChain("Let me know what you'd like to do!"), brain, state, [], TODAY)
    assert text is None
    assert not (state / "latest_brief.json").exists()
    assert json.loads((state / "brief_status.json").read_text())["outcome"] == "no_bullets"
    assert not notifications


def test_chain_error_is_swallowed_with_breadcrumb(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)

    class BoomChain:
        def complete(self, *a):
            raise RuntimeError("quota")

    assert run_brief(BoomChain(), brain, state, [], TODAY) is None
    assert json.loads((state / "brief_status.json").read_text())["outcome"].startswith("error")


def test_journal_slice_included_when_present(tmp_path, monkeypatch):
    notifications = []
    brain, state = _setup(tmp_path, monkeypatch, notifications)
    journal = brain / "kai" / "journal"
    journal.mkdir()
    (journal / "2026-07-10.md").write_text("- decided vyoma uses graphql")
    (journal / "2026-07-11.md").write_text("- rubber-stamped the schema, regretted it")
    chain = FakeChain(GOOD_REPLY)
    run_brief(chain, brain, state, [], TODAY)
    system = chain.calls[0][1]
    assert "rubber-stamped the schema" in chain.calls[0][2][-1].content or "rubber-stamped the schema" in system


def test_brief_commits_only_loops_file_not_logs(tmp_path, monkeypatch):
    brain, state = _setup(tmp_path, monkeypatch, [])
    (brain / "kai" / "phone_log.jsonl").write_text("{}")
    calls = []
    monkeypatch.setattr("agentic_os.brief.maybe_commit", lambda *a, **k: calls.append(k.get("paths")))
    write_loops(brain, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    run_brief(FakeChain(GOOD_REPLY), brain, state, [Finding("proj-vyoma", "untouched", 10.0)], TODAY)
    assert calls == [("kai/loops.md",)]
