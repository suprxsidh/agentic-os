import json
import re
from datetime import date

import pytest

from agentic_os import cli, managers


class Chain:
    def __init__(self):
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append(system)
        if system.startswith("You are Kai, Suprasidh's companion"):  # the one router call
            return json.dumps([{"project": "alpha", "kind": "answer", "text": "how is alpha?"}])
        if system.startswith("You voice several"):
            return json.dumps({n: "Fine." for n in re.findall(r"^## (\S+)", messages[0].content, re.M)})
        return "Fine."


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    (tmp_path / "projects").mkdir()
    for n in ("alpha", "beta"):
        (tmp_path / "projects" / f"{n}.md").write_text(f"# {n}\n")
        managers.save_manager(tmp_path, managers.Manager(n, last_contact=date.today()))
    chain = Chain()
    monkeypatch.setattr(cli, "_build_chain", lambda: chain)
    return tmp_path, chain


def _run(capsys, *argv):
    code = cli.main(["managers", *argv])
    out = capsys.readouterr().out
    return code, json.loads(out)  # stdout must be exactly one JSON object


def test_list_json_shape(room, capsys):
    root, _ = room
    managers.set_ask(root, "beta", "tonight?")
    managers.add_deadline(root, "beta", date(2026, 12, 1), "demo")
    code, data = _run(capsys, "list", "--json")
    assert code == 0
    rows = {r["project"]: r for r in data["managers"]}
    assert set(rows["beta"]) == {"project", "band", "character", "personality", "ask",
                                 "green_light", "deadlines", "seated", "ask_since", "build", "chip"}
    assert rows["beta"]["ask"] == "tonight?" and rows["beta"]["seated"] is True
    assert rows["beta"]["deadlines"] == ["2026-12-01 demo"]
    assert rows["alpha"]["seated"] is False
    assert rows["alpha"]["character"] == managers.default_character("alpha")


def test_say_prints_one_json_object(room, capsys):
    _, chain = room
    code, data = _run(capsys, "say", "alpha", "how", "is", "it")
    assert code == 0 and data == {"project": "alpha", "text": "alpha: Fine.", "build": None,
                                  "error": "", "choices": []}
    assert sum(c.startswith("You are Kai, Suprasidh's companion") for c in chain.calls) == 1


def test_broadcast_and_kai(room, capsys):
    code, data = _run(capsys, "broadcast", "ideas?")
    assert code == 0 and data["answers"] == {"alpha": "Fine.", "beta": "Fine."}
    code, data = _run(capsys, "kai", "party tonight")
    assert code == 0 and data["picked"] == ["alpha"] and data["answers"]["alpha"] == "alpha: Fine."
    assert data["actions"] == []


def test_green_and_deadline(room, capsys):
    root, _ = room
    code, data = _run(capsys, "green", "alpha", "stop")
    assert code == 0 and "message" in data
    assert managers.load_manager(root, "alpha", date.today()).band == "blocked"
    code, data = _run(capsys, "deadline", "alpha", "2026-12-01", "demo day")
    assert code == 0
    assert managers.load_manager(root, "alpha", date.today()).deadlines == ["2026-12-01 demo day"]


@pytest.mark.parametrize("argv", [
    ["say", "ghost", "hi"], ["green", "ghost", "yes"], ["green", "alpha", "maybe"],
    ["deadline", "alpha", "notadate", "x"], ["say", "alpha"], ["broadcast"], ["kai"],
    ["deadline", "alpha"],
])
def test_errors_are_json_and_exit_1(room, capsys, argv):
    code, data = _run(capsys, *argv)
    assert code == 1 and set(data) == {"error"} and data["error"]


def test_chain_noise_never_reaches_stdout(room, capsys, monkeypatch):
    def noisy():
        print("provider banner")
        return Chain()
    monkeypatch.setattr(cli, "_build_chain", noisy)
    code, data = _run(capsys, "say", "alpha", "hi")
    assert code == 0 and data["text"] == "alpha: Fine."


def test_een_say_builds_no_chain(room, capsys, monkeypatch):
    root, _ = room
    (root / "projects" / "eagle-eye-networks.md").write_text("# e\n")
    monkeypatch.setattr(cli, "_build_chain", lambda: pytest.fail("chain built for EEN"))
    code, data = _run(capsys, "say", "eagle-eye-networks", "status")
    assert code == 0 and "work project" in data["text"]


def test_reply_still_works_and_bad_word_still_exits(room, capsys):
    assert cli.main(["managers", "reply", "alpha", "stale"]) == 0
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main(["managers", "reply", "alpha", "bogus"])


def test_list_json_asking_first_oldest_ask_then_name(room, capsys):
    root, _ = room
    for n in ("gamma", "delta"):
        (root / "projects" / f"{n}.md").write_text(f"# {n}\n")
    for n, since in (("gamma", date(2026, 11, 1)), ("beta", date(2026, 11, 3)), ("delta", date(2026, 11, 1))):
        m = managers.load_manager(root, n, date.today())
        m.ask, m.ask_since = "q", since
        managers.save_manager(root, m)
    code, data = _run(capsys, "list", "--json")
    names = [r["project"] for r in data["managers"]]
    assert names == ["delta", "gamma", "beta", "alpha"]
    rows = {r["project"]: r for r in data["managers"]}
    assert rows["delta"]["ask_since"] == "2026-11-01" and rows["alpha"]["ask_since"] == ""


@pytest.fixture
def dash(room):
    root, chain = room
    (root / "projects" / "-x.md").write_text("# x\n")
    managers.save_manager(root, managers.Manager("-x", last_contact=date.today()))
    return root, chain


def test_dash_project_say(dash, capsys):
    code, data = _run(capsys, "say", "--", "-x", "hello", "there")
    assert code == 0 and data["project"] == "-x" and data["text"] == "alpha: Fine."  # fake router picks alpha


def test_dash_project_green(dash, capsys):
    root, _ = dash
    code, data = _run(capsys, "green", "--", "-x", "stop")
    assert code == 0 and managers.load_manager(root, "-x", date.today()).band == "blocked"


def test_dash_project_deadline(dash, capsys):
    root, _ = dash
    code, data = _run(capsys, "deadline", "--", "-x", "2026-12-01", "demo day")
    assert code == 0
    assert managers.load_manager(root, "-x", date.today()).deadlines == ["2026-12-01 demo day"]


def test_dash_project_reply(dash, capsys):
    root, _ = dash
    code = cli.main(["managers", "reply", "--", "-x", "done"])
    assert code == 0 and "completed" in capsys.readouterr().out
    assert managers.load_manager(root, "-x", date.today()).band == "completed"


# --- ack ---------------------------------------------------------------------

def _asking(root, *names):
    for n in names:
        managers.set_ask(root, n, f"ask {n}")


def test_ack_acks_every_ask_and_keeps_text(room, capsys):
    root, _ = room
    _asking(root, "alpha", "beta")
    code, data = _run(capsys, "ack")
    assert code == 0 and sorted(data["acked"]) == ["alpha", "beta"]
    m = managers.load_manager(root, "alpha", date.today())
    assert m.acked is True and m.ask == "ask alpha"
    code, data = _run(capsys, "ack")  # nothing left to ack
    assert code == 0 and data == {"acked": []}


def test_say_acks_only_that_project(room, capsys):
    root, _ = room
    _asking(root, "alpha", "beta")
    _run(capsys, "say", "alpha", "hello")
    assert managers.load_manager(root, "alpha", date.today()).acked is True
    assert managers.load_manager(root, "beta", date.today()).acked is False


def test_green_and_reply_ack(room):
    root, _ = room
    _asking(root, "alpha", "beta")
    managers.green(root, "alpha", "yes", date.today())
    managers.reply(root, "beta", "stale", date.today())
    assert managers.load_manager(root, "alpha", date.today()).acked is True
    assert managers.load_manager(root, "beta", date.today()).acked is True


def test_list_and_say_carry_build_field(room, capsys, monkeypatch):
    from agentic_os import builds
    job = builds.Job(id="j1", project="alpha", request="add dark mode", status="finished")
    monkeypatch.setattr(builds, "open_jobs", lambda r, p: [job] if p == "alpha" else [])
    _, out = _run(capsys, "list")
    rows = {r["project"]: r for r in out["managers"]}
    assert rows["alpha"]["build"] == {"id": "j1", "status": "finished", "request": "add dark mode"}
    assert rows["beta"]["build"] is None
    _, out = _run(capsys, "say", "--", "alpha", "hi")
    assert out["build"]["id"] == "j1" and out["text"]


def test_ready_and_stopbuild_verbs(room, capsys, monkeypatch):
    from agentic_os import builds
    monkeypatch.setattr(builds, "mark_ready", lambda r, p: f"{p} ready")
    monkeypatch.setattr(builds, "stop_job", lambda r, p: f"{p} stopped")
    assert _run(capsys, "ready", "--", "alpha") == (0, {"message": "alpha ready"})
    assert _run(capsys, "stopbuild", "--", "alpha") == (0, {"message": "alpha stopped"})


class FailChain:
    """Records failures like ProviderChain, then raises."""
    def __init__(self):
        self.failures = []

    def complete(self, tier, system, messages):
        self.failures = [("claude_cli", "Not logged in"), ("gemini", "HTTP 503: busy")]
        raise RuntimeError("all providers failed")


_WHY = "Claude login: Not logged in; Gemini: HTTP 503: busy"
_SECRET = re.compile(r"key=|sk-|AQ\.|\?\w+=")


@pytest.mark.parametrize("argv", [["say", "alpha", "hi"], ["broadcast", "ideas?"],
                                  ["kai", "party tonight"]])
def test_failed_chain_gives_error_reason(room, capsys, monkeypatch, argv):
    monkeypatch.setattr(cli, "_build_chain", lambda: FailChain())
    code, data = _run(capsys, *argv)
    assert code == 0 and data["error"] == _WHY
    assert not _SECRET.search(data["error"])


@pytest.mark.parametrize("argv", [["say", "alpha", "hi"], ["broadcast", "ideas?"],
                                  ["kai", "party tonight"]])
def test_success_gives_empty_error(room, capsys, argv):
    code, data = _run(capsys, *argv)
    assert code == 0 and data["error"] == ""


def test_een_say_has_empty_error(room, capsys, monkeypatch):
    root, _ = room
    (root / "projects" / "eagle-eye-networks.md").write_text("# e\n")
    monkeypatch.setattr(cli, "_build_chain", lambda: pytest.fail("chain built for EEN"))
    code, data = _run(capsys, "say", "eagle-eye-networks", "status")
    assert code == 0 and data["error"] == ""


def test_lazy_chain_failures_empty_until_built():
    assert cli._LazyChain().failures == []
