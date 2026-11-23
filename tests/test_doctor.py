import json
import os
import time

from agentic_os import code_version, doctor, hands, hands_trace

NEEDS = {
    "play": [("binary", "sonora")],
    "claude_in_wezterm": [("binary", "wezterm"), ("binary", "sonora")],
    "transport": [("permission", "automation", "Arc"), ("app_setting", "Arc", "allow_js_apple_events")],
}


def _run(results, agentd=lambda: None):
    seen = []

    def make(kind):
        def fn(*a):
            seen.append((kind, *a))
            r = results.get((kind, *a), True)
            if isinstance(r, Exception):
                raise r
            return r
        return fn

    checks = {k: make(k) for k in ("binary", "permission", "app_setting")}
    return doctor.run_checks(NEEDS, checks, agentd), seen


def test_all_good_counts_checks():
    (problems, total, unknown), seen = _run({})
    assert problems == [] and unknown == 0
    assert total == 5  # 4 distinct needs + the agentd version check
    assert len(seen) == 4  # sonora is shared by two tools: checked once


def test_missing_binary_one_line_names_tools():
    (problems, _, _), _ = _run({("binary", "sonora"): False})
    assert len(problems) == 1
    assert "sonora" in problems[0] and "play, claude_in_wezterm" in problems[0] and "Fix:" in problems[0]


def test_unknown_is_not_a_problem():
    (problems, total, unknown), _ = _run({("permission", "automation", "Arc"): None,
                                          ("app_setting", "Arc", "allow_js_apple_events"): RuntimeError("x")})
    assert problems == [] and unknown == 2


def test_version_mismatch_reported():
    (problems, _, _), _ = _run({}, agentd=lambda: f"agentd runs old code: restart with {doctor.KICKSTART}")
    assert problems == [f"agentd runs old code: restart with {doctor.KICKSTART}"]


def test_agentd_stale_detection(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path))
    code_version.record_start()
    assert doctor.check_agentd_version() is None  # started now, code older
    rec = json.loads((tmp_path / "agentd_version.json").read_text())
    rec["started"] = time.time() - 10 ** 7  # started long before the newest source file
    (tmp_path / "agentd_version.json").write_text(json.dumps(rec))
    assert "agentd runs old code: restart with launchctl kickstart -k gui/$(id -u)/com.suprasidh.agentd" in \
        doctor.check_agentd_version()
    rec["pid"] = 999999  # agentd not running: nothing to report
    (tmp_path / "agentd_version.json").write_text(json.dumps(rec))
    assert doctor.check_agentd_version() is None


def test_real_check_without_tcc_is_unknown(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor.Path, "home", staticmethod(lambda: tmp_path))
    assert doctor.check_permission("accessibility", "") is None


def test_needs_cover_known_tools():
    assert set(hands.NEEDS) <= set(hands.REGISTRY)
    assert all(n[0] in ("binary", "permission", "app_setting") for ns in hands.NEEDS.values() for n in ns)


def test_log_row_has_version(tmp_path, monkeypatch):
    # hands records the version agentd wrote at its start (env or agentd_version.json) and never runs git (audit M5)
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTD_CODE_VERSION", "abc1234-test")
    hands_trace.start("hello")
    hands_trace.finish(0)
    row = json.loads((tmp_path / "log.jsonl").read_text().splitlines()[0])
    assert row["version"] == "abc1234-test" == code_version.recorded()


def test_version_falls_back_to_mtime(monkeypatch):
    monkeypatch.setattr(code_version, "_cache", {})
    monkeypatch.setattr(code_version, "_git", lambda *a: None)
    assert code_version.current().startswith("mtime-")
