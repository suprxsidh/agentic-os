"""Tests for Kai hands v3 block 3: find_file.
Spec: docs/superpowers/specs/2026-11-18-kai-hands-v3-design.md

INTERFACE CONTRACT (the coder implements exactly this)

New module src/agentic_os/hands_files.py. It must NOT import hands.py (hands_store, hands_tools are
fine). Failures raise hands_store.HandsError.

Injection points (module attributes, tests replace them):
  RUNNER(argv: list[str], timeout=10) -> subprocess.CompletedProcess   the only way to run a command.
  MTIME(path: str) -> float      modification time, epoch seconds. Default os.stat(path).st_mtime.
                                 Raising OSError drops that hit.
  NOW() -> float                 epoch seconds. Default time.time.
Home folder is Path.home() (tests set env HOME).

find_file(args: {"query": str, "days": int (optional)}) -> str
  query: non-empty after strip, no control characters, else HandsError (no RUNNER call).
  days: int >= 1 (bool rejected) else HandsError (no RUNNER call).
  1. One search call, exactly:
       ["mdfind","-onlyin",str(Path.home()),"-name",<query stripped>]      rc != 0 -> HandsError.
     stdout lines are paths (blank lines ignored, duplicates dropped).
  2. Drop every hit whose os.path.normpath is not strictly inside the home folder (so "/Users/ab2/x"
     is outside home "/Users/ab", and "<home>/../x" is outside).
  3. Drop hits whose MTIME raises OSError. With days: drop hits with MTIME(path) < NOW() - days*86400.
  4. Sort newest first (MTIME descending; ties by path ascending).
  5. Result:
     - no hit left: return "No file found for <query stripped>"; nothing opened.
     - exactly one hit: if its extension (case-insensitive) is .app, .command, .sh or .scpt, return a
       string with the file's basename and the words "not opened"; no open call. Otherwise one call
       ["open", <path>]; rc != 0 -> HandsError; return a string containing the basename.
       (a path is never executed; only `open` is used.)
     - several hits: no open call. Return "Which one?\n1. <basename>\n2. <basename>\n3. <basename>"
       for the top 3 only (fewer lines if fewer hits) and also hands_store.set_pending(<that same
       string>) so the next spoken answer has the question.
Logs: no row in HANDS_LOG may hold the query or a file name (this handler writes none).

hands.py (edit, block 4): REGISTRY gains
  "find_file": ({"query": (str, True), "days": (int, False)}, hands_files.find_file)
"""
import ast
import json
import subprocess
from pathlib import Path

import pytest

from agentic_os import hands, hands_store, hands_tools
from agentic_os import hands_files as hf
from agentic_os.hands_store import HandsError

NOW = 1_800_000_000.0
DAY = 86400.0


class Runner:
    def __init__(self, out="", rc=0):
        self.calls, self.out, self.rc = [], out, rc

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        if argv[0] == "mdfind":
            return subprocess.CompletedProcess(argv, self.rc, self.out, "boom" if self.rc else "")
        return subprocess.CompletedProcess(argv, self.rc if argv[0] == "open" else 0, "", "")

    def opens(self):
        return [c for c in self.calls if c[0] == "open"]


@pytest.fixture(autouse=True)
def no_real_tools(monkeypatch):
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hf, "RUNNER", no_real)
    monkeypatch.setattr(hf, "MTIME", no_real)
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(subprocess, "run", no_real)
    monkeypatch.setattr(subprocess, "Popen", no_real)
    monkeypatch.setattr(hf, "NOW", lambda: NOW)


def test_guard_blocks_real_calls():
    with pytest.raises(AssertionError, match="real tool call"):
        hf.RUNNER(["open", "x"])
    with pytest.raises(AssertionError, match="real tool call"):
        subprocess.run(["mdfind", "x"])


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    return h


def setup(monkeypatch, paths, ages_days=None, out=None, rc=0):
    """paths: hit paths. ages_days: {path: days old}; default 1 day, in order of mention."""
    r = Runner(out if out is not None else "\n".join(paths) + "\n", rc)
    ages = {p: 1 + i * 0.001 for i, p in enumerate(paths)}
    ages.update(ages_days or {})

    def mtime(p):
        if p not in ages or ages[p] is None:
            raise OSError("gone")
        return NOW - ages[p] * DAY
    monkeypatch.setattr(hf, "RUNNER", r)
    monkeypatch.setattr(hf, "MTIME", mtime)
    return r


def test_module_does_not_import_hands():
    tree = ast.parse(Path(hf.__file__).read_text())
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            assert not (n.level >= 1 and n.module == "hands")
            assert not (n.module is None and any(a.name == "hands" for a in n.names))
            assert n.module != "agentic_os.hands"
        if isinstance(n, ast.Import):
            assert all(a.name != "agentic_os.hands" for a in n.names)


def test_search_argv_is_exact(home, monkeypatch):
    r = setup(monkeypatch, [])
    hf.find_file({"query": "  tax return "})
    assert r.calls == [["mdfind", "-onlyin", str(home), "-name", "tax return"]]


def test_one_strong_hit_opens_with_open(home, monkeypatch):
    p = f"{home}/Documents/tax return 2025.pdf"
    r = setup(monkeypatch, [p])
    out = hf.find_file({"query": "tax return"})
    assert r.opens() == [["open", p]]
    assert "tax return 2025.pdf" in out


def test_several_hits_return_top_three_newest_first_and_ask(home, monkeypatch):
    ps = [f"{home}/a/old.txt", f"{home}/b/newest.txt", f"{home}/c/mid.txt", f"{home}/d/older.txt",
          f"{home}/e/ancient.txt"]
    r = setup(monkeypatch, ps, {ps[0]: 30, ps[1]: 1, ps[2]: 5, ps[3]: 20, ps[4]: 400})
    out = hf.find_file({"query": "txt"})
    assert r.opens() == []
    assert out == "Which one?\n1. newest.txt\n2. mid.txt\n3. older.txt"
    assert "old.txt" not in out.replace("older.txt", "") and "ancient" not in out
    assert hands_store.take_pending() == out


def test_two_hits_lists_two(home, monkeypatch):
    ps = [f"{home}/x/a.md", f"{home}/y/b.md"]
    r = setup(monkeypatch, ps, {ps[0]: 9, ps[1]: 2})
    assert hf.find_file({"query": "md"}) == "Which one?\n1. b.md\n2. a.md"
    assert r.opens() == []


def test_ties_break_by_path(home, monkeypatch):
    ps = [f"{home}/b.txt", f"{home}/a.txt"]
    setup(monkeypatch, ps, {ps[0]: 3, ps[1]: 3})
    assert hf.find_file({"query": "txt"}).splitlines()[1:] == ["1. a.txt", "2. b.txt"]


def test_no_hit_message(home, monkeypatch):
    r = setup(monkeypatch, [], out="")
    assert hf.find_file({"query": " zzz "}) == "No file found for zzz"
    assert r.opens() == []


def test_hits_outside_home_are_dropped(home, monkeypatch):
    outside = ["/etc/passwd", f"{home}2/file.txt", f"{home}/../other/file.txt", str(home), "/Applications/X.pdf"]
    r = setup(monkeypatch, outside)
    assert hf.find_file({"query": "file"}) == "No file found for file"
    assert r.opens() == []


def test_one_inside_among_outside_opens_the_inside_one(home, monkeypatch):
    inside = f"{home}/Desktop/plan.pdf"
    r = setup(monkeypatch, ["/etc/hosts", inside, f"{home}2/plan.pdf"])
    hf.find_file({"query": "plan"})
    assert r.opens() == [["open", inside]]


@pytest.mark.parametrize("name", ["Tool.app", "run.command", "go.sh", "x.scpt", "Tool.APP", "RUN.Command",
                                  "go.SH", "x.SCPT"])
def test_apps_and_scripts_are_shown_not_opened(home, monkeypatch, name):
    p = f"{home}/Downloads/{name}"
    r = setup(monkeypatch, [p])
    out = hf.find_file({"query": "x"})
    assert r.opens() == []
    assert name in out and "not opened" in out


@pytest.mark.parametrize("name", ["notes.txt", "pic.png", "thing.app.pdf", "shell.shx", "script.pdf"])
def test_normal_files_open(home, monkeypatch, name):
    p = f"{home}/Documents/{name}"
    r = setup(monkeypatch, [p])
    hf.find_file({"query": "x"})
    assert r.opens() == [["open", p]]


def test_several_hits_with_an_app_never_open_anything(home, monkeypatch):
    ps = [f"{home}/A.app", f"{home}/b.txt"]
    r = setup(monkeypatch, ps)
    out = hf.find_file({"query": "x"})
    assert r.opens() == [] and out.startswith("Which one?")


def test_days_filter_keeps_recent_only(home, monkeypatch):
    ps = [f"{home}/recent.txt", f"{home}/stale.txt"]
    r = setup(monkeypatch, ps, {ps[0]: 2, ps[1]: 10})
    hf.find_file({"query": "txt", "days": 3})
    assert r.opens() == [["open", ps[0]]]


def test_days_boundary_is_inclusive(home, monkeypatch):
    p = f"{home}/edge.txt"
    r = setup(monkeypatch, [p], {p: 3})
    hf.find_file({"query": "edge", "days": 3})
    assert r.opens() == [["open", p]]


def test_days_filter_can_leave_nothing(home, monkeypatch):
    p = f"{home}/old.txt"
    r = setup(monkeypatch, [p], {p: 50})
    assert hf.find_file({"query": "old", "days": 7}) == "No file found for old"
    assert r.opens() == []


def test_without_days_old_files_are_kept(home, monkeypatch):
    p = f"{home}/old.txt"
    r = setup(monkeypatch, [p], {p: 3000})
    hf.find_file({"query": "old"})
    assert r.opens() == [["open", p]]


def test_hit_that_vanished_is_dropped(home, monkeypatch):
    ps = [f"{home}/gone.txt", f"{home}/here.txt"]
    r = setup(monkeypatch, ps, {ps[0]: None})
    hf.find_file({"query": "txt"})
    assert r.opens() == [["open", ps[1]]]


def test_duplicate_and_blank_lines_ignored(home, monkeypatch):
    p = f"{home}/one.txt"
    r = setup(monkeypatch, [p], out=f"\n{p}\n\n{p}\n")
    hf.find_file({"query": "one"})
    assert r.opens() == [["open", p]]


@pytest.mark.parametrize("query", ["", "   ", "a\nb", "x\x00y"])
def test_bad_query_rejected_before_any_command(home, monkeypatch, query):
    r = setup(monkeypatch, [])
    with pytest.raises(HandsError):
        hf.find_file({"query": query})
    assert r.calls == []


@pytest.mark.parametrize("days", [0, -1, True])
def test_bad_days_rejected_before_any_command(home, monkeypatch, days):
    r = setup(monkeypatch, [])
    with pytest.raises(HandsError):
        hf.find_file({"query": "x", "days": days})
    assert r.calls == []


def test_query_with_shell_chars_is_one_argv_item(home, monkeypatch):
    r = setup(monkeypatch, [])
    hf.find_file({"query": 'a"; rm -rf ~ #'})
    assert r.calls == [["mdfind", "-onlyin", str(home), "-name", 'a"; rm -rf ~ #']]


def test_search_failure_raises(home, monkeypatch):
    setup(monkeypatch, [], rc=1)
    with pytest.raises(HandsError):
        hf.find_file({"query": "x"})


def test_open_failure_raises(home, monkeypatch):
    p = f"{home}/a.txt"
    r = setup(monkeypatch, [p])
    r.rc = 0
    orig = r.__call__

    class Failing(Runner):
        def __call__(self, argv, timeout=10):
            self.calls.append(list(argv))
            if argv[0] == "open":
                return subprocess.CompletedProcess(argv, 1, "", "no app")
            return subprocess.CompletedProcess(argv, 0, f"{p}\n", "")
    f = Failing()
    monkeypatch.setattr(hf, "RUNNER", f)
    with pytest.raises(HandsError):
        hf.find_file({"query": "a"})


def test_no_log_row_holds_query_or_file_name(home, monkeypatch, tmp_path):
    setup(monkeypatch, [f"{home}/SECRETNAME.txt"])
    hf.find_file({"query": "SECRETQUERY"})
    log = tmp_path / "hands_log.jsonl"
    if log.exists():
        assert "SECRET" not in log.read_text()


def test_registry_has_find_file_with_schema():
    assert hands.REGISTRY["find_file"][0] == {"query": (str, True), "days": (int, False)}
    assert callable(hands.REGISTRY["find_file"][1])


def test_parse_reply_accepts_find_file_step():
    steps = [{"tool": "find_file", "args": {"query": "tax", "days": 7}}]
    out = hands.parse_reply(json.dumps({"steps": steps, "say": "", "actions_heard": 1}))
    assert out["steps"][0]["tool"] == "find_file"
