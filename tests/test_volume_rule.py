import json
from datetime import date, datetime, timedelta

from agentic_os import volume_rule as vr
from agentic_os.volume_rule import Snapshot

NOW = datetime(2026, 11, 20, 10, 0)  # well past observe_until


def live_rule(**kw):
    rule = {"version": 1, "mode": "live", "observe_until": "2026-11-11", "last_fire": None,
            "fires": 0, "would_fires": 0, "overrides": 0}
    rule.update(kw)
    return rule


def seen(place="office", hp=False):
    return {"place": place, "headphones": hp}


def snap(place="office", hp=False, muted=False, vol=50):
    return Snapshot(place, hp, muted, vol)


def test_enter_office_no_headphones_mutes():
    rule, action, events = vr.step(live_rule(last_seen=seen("home")), snap("other"), snap("office"), True, NOW)
    assert action == "mute"
    assert rule["fires"] == 1 and rule["last_fire"]["action"] == "mute"
    assert [e["kind"] for e in events] == ["rule_fired"]


def test_headphones_connect_at_office_unmutes():
    _, action, _ = vr.step(live_rule(last_seen=seen()), snap(muted=True), snap(hp=True, muted=True), True, NOW)
    assert action == "unmute"


def test_enter_home_unmutes():
    _, action, _ = vr.step(live_rule(last_seen=seen()), snap("other", muted=True), snap("home", muted=True), True, NOW)
    assert action == "unmute"


def test_other_place_no_action():
    _, action, _ = vr.step(live_rule(), snap("office"), snap("other"), True, NOW)
    assert action is None


def test_unchanged_snapshot_no_action():
    _, action, _ = vr.step(live_rule(last_seen=seen()), snap(), snap(), True, NOW)
    assert action is None


def test_already_muted_no_action_no_override():
    rule, action, events = vr.step(live_rule(last_seen=seen("home")), snap("other", muted=True), snap("office", muted=True), True, NOW)
    assert action is None and rule["fires"] == 0 and rule["overrides"] == 0 and events == []


def test_observe_mode_counts_would_fire():
    r = live_rule(mode="observe", observe_until="2026-11-25", last_seen=seen("home"))
    rule, action, events = vr.step(r, snap("other"), snap("office"), True, NOW)
    assert action is None and rule["would_fires"] == 1 and rule["fires"] == 0
    assert events[0]["kind"] == "rule_would"


def test_observe_ends_goes_live():
    r = live_rule(mode="observe", observe_until="2026-11-20", last_seen=seen("home"))
    rule, action, _ = vr.step(r, snap("other"), snap("office"), True, NOW)
    assert rule["mode"] == "live" and action == "mute"


def test_unstable_place_no_action():
    _, action, _ = vr.step(live_rule(last_seen=seen("home")), snap("other"), snap("office"), False, NOW)
    assert action is None


def _after_fire(minutes):
    fired = NOW - timedelta(minutes=minutes)
    return live_rule(fires=1, last_fire={"t": fired.isoformat(timespec="seconds"), "action": "mute"})


def test_unmute_within_30_min_is_override():
    rule, action, events = vr.step(_after_fire(10), snap(muted=True), snap(muted=False), True, NOW)
    assert action is None and rule["overrides"] == 1
    assert events[0]["kind"] == "rule_override"


def test_unmute_after_40_min_is_not_override():
    rule, _, _ = vr.step(_after_fire(40), snap(muted=True), snap(muted=False), True, NOW)
    assert rule["overrides"] == 0


def test_load_rule_defaults_written(tmp_path):
    rule = vr.load_rule(tmp_path, date(2026, 11, 4))
    assert rule["mode"] == "observe" and rule["observe_until"] == "2026-11-11"
    assert json.loads((tmp_path / "kai" / "rules" / "office-volume.json").read_text()) == rule


def test_load_rule_non_dict_resets(tmp_path):
    p = tmp_path / "kai" / "rules" / "office-volume.json"
    p.parent.mkdir(parents=True)
    for bad in ("[1, 2]", "null", "not json", '"str"'):
        p.write_text(bad)
        assert vr.load_rule(tmp_path, date(2026, 11, 4))["mode"] == "observe"


def test_load_rule_roundtrip(tmp_path):
    rule = vr.load_rule(tmp_path, date(2026, 11, 4))
    rule["fires"] = 3
    vr.save_rule(tmp_path, rule)
    assert vr.load_rule(tmp_path, date(2026, 11, 4))["fires"] == 3


def test_restart_same_place_no_action():
    _, action, _ = vr.step(live_rule(last_seen=seen()), None, snap(), True, NOW)
    assert action is None


def test_boot_at_office_after_home_mutes():
    rule, action, _ = vr.step(live_rule(last_seen=seen("home")), None, snap(), True, NOW)
    assert action == "mute" and rule["last_seen"] == seen()


def test_wifi_drop_no_action():
    rule = live_rule(last_seen=seen())
    rule, action, _ = vr.step(rule, snap(), snap("other"), True, NOW)
    assert action is None and rule["last_seen"] == seen()
    _, action, _ = vr.step(rule, snap("other"), snap(), True, NOW)
    assert action is None


def test_first_run_stores_last_seen_no_action():
    rule, action, _ = vr.step(live_rule(), None, snap(), True, NOW)
    assert action is None and rule["last_seen"] == seen()


def test_step_does_not_mutate_input():
    r = live_rule(last_seen=seen("home"))
    vr.step(r, None, snap(), True, NOW)
    assert r["fires"] == 0 and r["last_seen"] == seen("home")


def test_load_rule_bad_counter_resets_but_keeps_observe_until(tmp_path):
    p = tmp_path / "kai" / "rules" / "office-volume.json"
    p.parent.mkdir(parents=True)
    for bad in ({"fires": "x"}, {"overrides": 1.5}, {"version": None}, {"would_fires": True}, {"mode": "weird"}):
        p.write_text(json.dumps(live_rule(observe_until="2026-11-11", **bad)))
        r = vr.load_rule(tmp_path, date(2026, 11, 4))
        assert r["observe_until"] == "2026-11-11" and r["mode"] == "observe" and r["fires"] == 0


def test_load_rule_bad_date_gets_default(tmp_path):
    p = tmp_path / "kai" / "rules" / "office-volume.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(live_rule(observe_until="nope")))
    assert vr.load_rule(tmp_path, date(2026, 11, 4))["observe_until"] == "2026-11-11"


def test_save_rule_skips_unchanged_and_is_atomic(tmp_path):
    rule = vr.load_rule(tmp_path, date(2026, 11, 4))
    p = tmp_path / "kai" / "rules" / "office-volume.json"
    m = p.stat().st_mtime_ns
    vr.save_rule(tmp_path, dict(rule))
    assert p.stat().st_mtime_ns == m
    vr.save_rule(tmp_path, {**rule, "fires": 2})
    assert json.loads(p.read_text())["fires"] == 2
    assert [f.name for f in p.parent.iterdir()] == ["office-volume.json"]
