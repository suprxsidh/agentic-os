import json
from pathlib import Path

from agentic_os import progress as p

STAGES = ["Plan", "Code", "Test", "Done"]


def hist(root):
    return [json.loads(x) for x in (root / "history.jsonl").read_text().splitlines()]


def test_running_summary_none_when_empty(tmp_path):
    assert p.running_summary(tmp_path, 100) is None
    assert p.running_summary(tmp_path / "missing", 100) is None


def test_running_summary_picks_newest_unfinished(tmp_path):
    p.start(tmp_path, "old", "kai-build", "old job", STAGES, "Plan", 1000)
    p.start(tmp_path, "new", "kai-build", "new job", STAGES, "Plan", 1100)
    p.move(tmp_path, "new", "Code", 1200)
    p.start(tmp_path, "fin", "kai-build", "finished", STAGES, "Plan", 1300)
    p.finish(tmp_path, "fin", "done", 1310)
    s = p.running_summary(tmp_path, 1200 + 130)
    assert s == {"label": "new job", "stage": "Code", "step": 2, "steps": 4, "mins": 2, "left": None}


def test_running_summary_left_from_usual(tmp_path):
    for i in range(3):
        key = "h" + str(i)
        p.start(tmp_path, key, "kai-build", "h", STAGES, "Plan", 0)
        p.move(tmp_path, key, "Code", 600)
        p.finish(tmp_path, key, "done", 600)
    p.start(tmp_path, "now", "kai-build", "x", STAGES, "Plan", 5000)
    s = p.running_summary(tmp_path, 5000 + 240)
    assert s["mins"] == 4 and s["left"] == 6
    s = p.running_summary(tmp_path, 5000 + 1700)
    assert s["left"] == 0


def test_running_summary_ignores_file_with_no_event_in_30_min(tmp_path):
    p.start(tmp_path, "old", "kai-build", "old job", STAGES, "Plan", 1000)
    assert p.running_summary(tmp_path, 1000 + 29 * 60) is not None
    assert p.running_summary(tmp_path, 1000 + 31 * 60) is None


def test_running_summary_skips_files_the_live_check_rejects(tmp_path):
    p.start(tmp_path, "gone", "kai-build", "gone job", STAGES, "Plan", 1000)
    p.start(tmp_path, "alive", "kai-build", "alive job", STAGES, "Plan", 900)
    s = p.running_summary(tmp_path, 1100, live=lambda k: k == "alive")
    assert s["label"] == "alive job"
    assert p.running_summary(tmp_path, 1100, live=lambda k: False) is None


def test_start_writes_file(tmp_path):
    s = p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 1000)
    assert p.load(tmp_path, "k") == s
    assert s["v"] == 1 and s["result"] is None
    assert s["events"] == [{"stage": "Plan", "at": 1000, "usual": None}]


def test_move_appends_event_and_history(tmp_path):
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 1000)
    s = p.move(tmp_path, "k", "Code", 1090)
    assert [e["stage"] for e in s["events"]] == ["Plan", "Code"]
    assert hist(tmp_path) == [{"kind": "kai-build", "stage": "Plan", "secs": 90}]


def test_move_same_stage_is_noop(tmp_path):
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 1000)
    p.move(tmp_path, "k", "Plan", 1050)
    assert len(p.load(tmp_path, "k")["events"]) == 1
    assert not (tmp_path / "history.jsonl").exists()


def test_stage_can_repeat_and_unknown_stage_is_added(tmp_path):
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    p.move(tmp_path, "k", "Test", 10)
    p.move(tmp_path, "k", "Code", 20)
    s = p.move(tmp_path, "k", "Test", 30)
    assert [e["stage"] for e in s["events"]].count("Test") == 2
    s = p.move(tmp_path, "k", "Lint", 40)
    assert s["stages"][-1] == "Lint"


def test_finish_sets_result_and_keeps_file(tmp_path):
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    s = p.finish(tmp_path, "k", "done", 120)
    assert s["result"] == "done"
    assert (tmp_path / "k.json").exists()
    assert hist(tmp_path)[-1] == {"kind": "kai-build", "stage": "Plan", "secs": 120}


def test_load_missing_and_corrupt(tmp_path):
    assert p.load(tmp_path, "nope") is None
    (tmp_path / "bad.json").write_text("{not json")
    assert p.load(tmp_path, "bad") is None


def test_usual_none_at_two_runs_set_at_three(tmp_path):
    for secs in (60, 120):
        p._append_history(tmp_path, "k", "Code", secs)
    assert p.usual(tmp_path, "k", "Code") is None
    p._append_history(tmp_path, "k", "Code", 300)
    assert p.usual(tmp_path, "k", "Code") == [60, 300]
    assert p.usual(tmp_path, "k", "Test") is None
    assert p.usual(tmp_path, "other", "Code") is None


def test_usual_uses_last_five(tmp_path):
    for secs in (1, 100, 200, 300, 400, 500):
        p._append_history(tmp_path, "k", "Code", secs)
    assert p.usual(tmp_path, "k", "Code") == [100, 500]


def test_usual_lands_on_event_at_move(tmp_path):
    for secs in (240, 300, 600):
        p._append_history(tmp_path, "kai-build", "Code", secs)
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    s = p.move(tmp_path, "k", "Code", 90)
    assert s["events"][-1]["usual"] == [240, 600]


def test_display_with_and_without_stages(tmp_path):
    s = p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    assert p.display(s, 130) == "Plan 1/4, 2 min"
    s["events"][-1]["usual"] = [60, 180]
    assert p.display(s, 130) == "Plan 1/4, 2 min, usual 1-3 min"
    s2 = p.start(tmp_path, "j", "build", "dataset", [], "dataset", 0)
    assert p.display(s2, 250) == "dataset, 4 min"


def test_timeline(tmp_path):
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    p.move(tmp_path, "k", "Code", 60)
    s = p.move(tmp_path, "k", "Test", 420)
    assert p.timeline(s, 540) == "Plan 1 min, Code 6 min, Test 2 min"


def test_write_is_temp_then_rename(tmp_path, monkeypatch):
    calls = []
    real = p.os.replace
    monkeypatch.setattr(p.os, "replace", lambda a, b: (calls.append((Path(a), Path(b))), real(a, b)))
    p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    (src, dst), = calls
    assert src.parent == dst.parent == tmp_path and src != dst
    assert sorted(x.name for x in tmp_path.iterdir()) == ["k.json"]


def test_failed_write_leaves_no_partial(tmp_path, monkeypatch):
    def boom(a, b):
        raise OSError("x")
    monkeypatch.setattr(p.os, "replace", boom)
    try:
        p.start(tmp_path, "k", "kai-build", "fix", STAGES, "Plan", 0)
    except OSError:
        pass
    assert list(tmp_path.iterdir()) == []


def test_golden_fixture_matches_format():
    g = json.loads((Path(__file__).parent / "fixtures" / "run_status_golden.json").read_text())
    assert p.display(g, 1795000090 + 150) == "Code 2/6, 2 min, usual 4-10 min"
