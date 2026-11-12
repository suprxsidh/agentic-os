from datetime import date, datetime
from pathlib import Path

from agentic_os import office, routines

ARP = """? (192.168.1.1) at 78:18:ec:6d:15:80 on en6 ifscope [ethernet]
? (192.168.1.16) at 0:e0:4c:36:2:e0 on en6 ifscope [ethernet]
? (192.168.2.1) at 78:18:ec:6d:18:14 on en0 ifscope [ethernet]
? (192.168.2.9) at (incomplete) on en0 ifscope [ethernet]
"""
NETSTAT = """Routing tables
Internet:
Destination        Gateway            Flags               Netif Expire
default            192.168.1.1        UGScg                 en6
default            192.168.2.1        UGScIg                en0
10.0.0/24          link#4             UCS                   en0
"""

WED = datetime(2026, 10, 14, 9, 30)
SAT = datetime(2026, 10, 17, 9, 30)
OFFICE = {"78:18:ec:6d:15:80"}


def test_normalize_mac_pads_octets():
    assert office.normalize_mac("0:e0:4c:36:2:E0") == "00:e0:4c:36:02:e0"
    assert office.normalize_mac("(incomplete)") is None


def test_parse_default_gateways():
    assert office.parse_default_gateways(NETSTAT) == [("en6", "192.168.1.1"), ("en0", "192.168.2.1")]


def test_gateway_macs_from_arp():
    gws = [("en6", "192.168.1.1"), ("en0", "192.168.2.1")]
    assert office.gateway_macs(ARP, gws) == {
        "en6": "78:18:ec:6d:15:80",
        "en0": "78:18:ec:6d:18:14",
    }


def test_gateway_macs_skips_incomplete_and_wrong_iface():
    assert office.gateway_macs(ARP, [("en0", "192.168.2.9"), ("en6", "192.168.2.1")]) == {}


def test_at_office_matches_any_known_mac():
    assert routines.at_office({"en6": "78:18:ec:6d:15:80"}, OFFICE)
    assert not routines.at_office({"en0": "78:18:ec:6d:18:14"}, OFFICE)
    assert not routines.at_office({"en6": "78:18:ec:6d:15:80"}, set())


def test_workday():
    assert routines.is_workday(WED)
    assert not routines.is_workday(SAT)


def test_marker_says_today():
    assert routines.marker_says_today("2026-10-14\n", date(2026, 10, 14))
    assert not routines.marker_says_today("2026-10-13", date(2026, 10, 14))
    assert not routines.marker_says_today(None, date(2026, 10, 14))
    assert not routines.marker_says_today("garbage", date(2026, 10, 14))


def test_decide_runs_when_all_clear():
    d = routines.decide(WED, at_office=True, marker=None, state={})
    assert d.run and d.reason == "go"


def test_decide_skips_weekend_first():
    assert routines.decide(SAT, True, None, {}).reason == "not-workday"


def test_decide_skips_not_office():
    assert routines.decide(WED, False, None, {}).reason == "not-office"


def test_decide_skips_marker_today():
    assert routines.decide(WED, True, "2026-10-14", {}).reason == "marker-today"


def test_decide_skips_ran_today_in_state():
    assert routines.decide(WED, True, None, {"ran": "2026-10-14"}).reason == "ran-today"


def test_cancel_blocks_same_day_only():
    assert routines.decide(WED, True, None, {"cancelled": "2026-10-14"}).reason == "cancelled-today"
    assert routines.decide(WED, True, None, {"cancelled": "2026-10-13"}).run


def test_no_noon_cutoff():
    late = datetime(2026, 10, 14, 16, 45)
    assert routines.decide(late, True, None, {}).run


def test_state_roundtrip_and_bad_files(tmp_path: Path):
    assert routines.load_state(tmp_path) == {}
    routines.mark(tmp_path, "cancelled", date(2026, 10, 14))
    assert routines.load_state(tmp_path)["cancelled"] == "2026-10-14"
    (tmp_path / "routines_state.json").write_text('"str"')
    assert routines.load_state(tmp_path) == {}


def test_office_list_learn_and_load(tmp_path: Path):
    assert routines.load_office_macs(tmp_path) == set()
    routines.learn_office(tmp_path, {"en6": "78:18:EC:6D:15:80"})
    assert routines.load_office_macs(tmp_path) == {"78:18:ec:6d:15:80"}
    routines.learn_office(tmp_path, {"en6": "78:18:ec:6d:15:80"})
    assert (tmp_path / "kai" / "office-macs.txt").read_text().count("78:18") == 1


def test_journal_line_appends(tmp_path: Path):
    routines.journal(tmp_path, WED, "office morning: skipped (not-office)")
    routines.journal(tmp_path, WED, "office morning: dry-run")
    text = (tmp_path / "kai" / "journal" / "2026-10-14.md").read_text()
    assert text.startswith("# 2026-10-14 (Wednesday)\n")
    assert text.count("- ") == 2 and "09:30" in text


def test_cli_learn_office_needs_confirm(tmp_path, monkeypatch, capsys):
    from agentic_os import cli

    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    monkeypatch.setattr(office, "current_fingerprints", lambda: {"en6": "78:18:ec:6d:15:80"})
    cli.main(["routines", "learn-office"])
    assert "78:18:ec:6d:15:80" in capsys.readouterr().out
    assert routines.load_office_macs(tmp_path) == set()
    cli.main(["routines", "learn-office", "--confirm"])
    assert routines.load_office_macs(tmp_path) == {"78:18:ec:6d:15:80"}


def test_dhcp_tag_parse_and_token():
    summary = (
        "option_224 (opaque): \n"
        "0000  46 47 31 32 30 47 54 4b  32 34 30 31 33 31 32 32  FG120GTK24013122\n"
        "0010  00                                                .               \n\nend (none):\n"
    )
    assert office.parse_dhcp_tag(summary) == "dhcp224:FG120GTK24013122"
    assert office.parse_dhcp_tag("nothing here") is None
    assert office.normalize_token("dhcp224:FG1") == "dhcp224:FG1"
    assert office.normalize_token("junk") is None


# ---- run_morning (phase 3) ----
from agentic_os.routines import MorningEnv, run_morning  # noqa: E402


def _env(tmp_path, *, dry=True, cancel=False, office_ok=True, marker=None, launched=None):
    shown = []

    def show(seconds, on_result):
        shown.append(seconds)
        on_result(cancel)

    return MorningEnv(
        brain_root=tmp_path / "brain",
        state_dir=tmp_path / "state",
        folder=tmp_path / "vs",
        marker_path=tmp_path / "marker",
        flag_path=tmp_path / "kai" / "morning-go",
        dry_run=dry,
        get_fingerprints=lambda: {"en6": "78:18:ec:6d:15:80"} if office_ok else {},
        show_countdown=show,
        launch=(lambda folder: launched.append(folder)) if launched is not None else (lambda f: None),
    ), shown


def _journal(tmp_path):
    p = tmp_path / "brain" / "kai" / "journal" / "2026-10-14.md"
    return p.read_text() if p.exists() else ""


def test_run_morning_dry_run_logs_and_launches_nothing(tmp_path):
    (tmp_path / "brain" / "kai").mkdir(parents=True)
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    launched = []
    env, shown = _env(tmp_path, launched=launched)
    assert run_morning(WED, env) == "dry-run"
    assert shown == [10] and launched == []
    assert "dry-run" in _journal(tmp_path) and "WOULD" in _journal(tmp_path)
    assert not env.flag_path.exists()
    assert routines.load_state(env.state_dir)["dryran"] == "2026-10-14"
    assert run_morning(WED, env) == "skip:dry-ran-today"


def test_run_morning_live_launches_and_marks(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    launched = []
    env, _ = _env(tmp_path, dry=False, launched=launched)
    assert run_morning(WED, env) == "ran"
    assert launched == [env.folder] and env.flag_path.exists()
    assert routines.load_state(env.state_dir)["ran"] == "2026-10-14"
    assert run_morning(WED, env) == "skip:ran-today"


def test_run_morning_cancel_blocks_rest_of_day(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    launched = []
    env, _ = _env(tmp_path, dry=False, cancel=True, launched=launched)
    assert run_morning(WED, env) == "cancelled"
    assert launched == [] and not env.flag_path.exists()
    assert "cancelled" in _journal(tmp_path)
    assert run_morning(WED, env) == "skip:cancelled-today"


def test_run_morning_dry_cancel_does_not_block_live(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, _ = _env(tmp_path, dry=True, cancel=True)
    assert run_morning(WED, env) == "cancelled"
    assert "cancelled" not in routines.load_state(env.state_dir)


def test_run_morning_skips_quietly_when_not_office_or_weekend(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, shown = _env(tmp_path, office_ok=False)
    assert run_morning(WED, env) == "skip:not-office"
    assert run_morning(SAT, env) == "skip:not-workday"
    assert shown == [] and _journal(tmp_path) == ""


def test_run_morning_marker_skip_journals_once(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, shown = _env(tmp_path)
    env.marker_path.write_text("2026-10-14\n")
    assert run_morning(WED, env) == "skip:marker-today"
    assert run_morning(WED, env) == "skip:marker-today"
    assert shown == [] and _journal(tmp_path).count("already ran today") == 1


def _vpn_env(tmp_path, calls, *, dry=False, vpn_fail=False, marker=False):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, _ = _env(tmp_path, dry=dry)

    def vpn():
        calls.append("vpn")
        if vpn_fail:
            raise FileNotFoundError("app not found")

    env.launch = lambda folder: calls.append("ide")
    env.launch_vpn = vpn
    if marker:
        env.marker_path.write_text("2026-10-14\n")
    return env


def test_live_launches_vpn_then_ide(tmp_path):
    calls = []
    env = _vpn_env(tmp_path, calls)
    assert run_morning(WED, env) == "ran"
    assert calls == ["vpn", "ide"]
    assert "launched OpenVPN Connect" in _journal(tmp_path)


def test_vpn_failure_does_not_stop_ide(tmp_path):
    calls = []
    env = _vpn_env(tmp_path, calls, vpn_fail=True)
    assert run_morning(WED, env) == "ran"
    assert calls == ["vpn", "ide"]
    assert "OpenVPN Connect did not launch (app not found)" in _journal(tmp_path)


def test_dry_run_launches_no_vpn(tmp_path):
    calls = []
    env = _vpn_env(tmp_path, calls, dry=True)
    assert run_morning(WED, env) == "dry-run"
    assert calls == [] and "WOULD touch morning-go, launch OpenVPN Connect" in _journal(tmp_path)


def test_skip_if_already_ran_launches_neither(tmp_path):
    calls = []
    env = _vpn_env(tmp_path, calls, marker=True)
    assert run_morning(WED, env) == "skip:marker-today"
    assert calls == []


def test_run_morning_launch_failure_is_journaled(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, _ = _env(tmp_path, dry=False)

    def boom(folder):
        raise OSError("no app")

    env2 = MorningEnv(**{**env.__dict__, "launch": boom})
    assert run_morning(WED, env2) == "failed"
    assert "failed" in _journal(tmp_path)
    assert "ran" not in routines.load_state(env.state_dir)


def test_assume_office_skips_fingerprint(tmp_path):
    env, shown = _env(tmp_path, office_ok=False)
    env.assume_office = True
    assert run_morning(WED, env) == "dry-run"


def test_off_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_HOME", str(tmp_path))
    assert routines.routines_enabled()
    (tmp_path / "routines-off").touch()
    assert not routines.routines_enabled()


def test_dry_run_default(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    monkeypatch.delenv("KAI_ROUTINES_DRYRUN", raising=False)
    assert routines.dry_run_default()
    monkeypatch.setenv("KAI_ROUTINES_DRYRUN", "0")
    assert not routines.dry_run_default()


# ---- persistent mode, status, last outcome ----
def test_mode_file_roundtrip_and_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    monkeypatch.delenv("KAI_ROUTINES_DRYRUN", raising=False)
    assert routines.dry_run_default()  # no file -> dry
    routines.set_mode(tmp_path, "live")
    assert (tmp_path / "kai" / "routines-mode").read_text().strip() == "live"
    assert not routines.dry_run_default()
    monkeypatch.setenv("KAI_ROUTINES_DRYRUN", "1")  # env wins
    assert routines.dry_run_default()
    monkeypatch.delenv("KAI_ROUTINES_DRYRUN")
    routines.set_mode(tmp_path, "dry")
    assert routines.dry_run_default()
    (tmp_path / "kai" / "routines-mode").write_text("garbage")
    assert routines.dry_run_default()  # unknown value -> safe default


def test_cli_live_dry_status(tmp_path, monkeypatch, capsys):
    from agentic_os import cli

    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("KAI_HOME", str(tmp_path / "kai"))
    monkeypatch.delenv("KAI_ROUTINES_DRYRUN", raising=False)
    monkeypatch.setattr(office, "current_fingerprints", lambda: {})
    assert cli.main(["routines", "live"]) == 0
    assert "LIVE" in capsys.readouterr().out
    assert cli.main(["routines", "status"]) == 0
    out = capsys.readouterr().out
    assert "mode: LIVE" in out and "enabled: yes" in out and "office list" in out and "last run: never" in out
    routines.record_last(tmp_path / "state", datetime(2026, 10, 15, 9, 31), "ran")
    assert cli.main(["routines", "dry"]) == 0
    assert "DRY" in capsys.readouterr().out
    cli.main(["routines", "status"])
    out = capsys.readouterr().out
    assert "mode: DRY" in out and "2026-10-15 09:31 live:ran" in out


def test_run_morning_records_last_outcome(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, _ = _env(tmp_path, dry=False)
    run_morning(WED, env)
    assert routines.load_state(env.state_dir)["last_run"] == "2026-10-14 09:30 live:ran"


def test_live_fire_and_cancelled_skip_are_journaled(tmp_path):
    routines.learn_office(tmp_path / "brain", {"en6": "78:18:ec:6d:15:80"})
    env, _ = _env(tmp_path, dry=False, cancel=True)
    run_morning(WED, env)
    assert "countdown started" in _journal(tmp_path)
    run_morning(WED, env)
    run_morning(WED, env)
    assert _journal(tmp_path).count("skipped, cancelled earlier today") == 1


def test_quiet_outcomes():
    assert routines.is_quiet("skip:not-office") and routines.is_quiet("skip:ran-today")
    assert routines.is_quiet("skip:not-workday") and routines.is_quiet("skip:dry-ran-today")
    assert not routines.is_quiet("skip:cancelled-today") and not routines.is_quiet("ran")


def test_countdown_panel_does_not_hide_when_app_inactive():
    """Smoke test 2026-10-15: an accessory app is never active, so a default NSPanel
    (hidesOnDeactivate=YES) never shows. The countdown must opt out."""
    import pytest

    appkit = pytest.importorskip("AppKit")
    appkit.NSApplication.sharedApplication()
    from agentic_os.ui import countdown

    panel = countdown.CountdownPanel.alloc().init()
    panel.setup_(("t", "d", 5, lambda c: None))
    try:
        assert panel.panel.hidesOnDeactivate() is False
    finally:
        panel.timer.invalidate()
        panel.panel.orderOut_(None)


def test_countdown_seconds_in_own_short_label():
    """Cosmetic bug 2026-10-15: long title clipped the seconds. They now have their own label."""
    import pytest

    appkit = pytest.importorskip("AppKit")
    appkit.NSApplication.sharedApplication()
    from agentic_os.ui import countdown

    assert countdown.seconds_text(42) == "42 s"
    panel = countdown.CountdownPanel.alloc().init()
    panel.setup_(("Kai: office morning (DRY RUN, launches nothing)", "d", 42, lambda c: None))
    try:
        assert panel.count_field.stringValue() == "42 s"
        assert panel.count_field.frame().size.width >= 300
    finally:
        panel.timer.invalidate()
        panel.panel.orderOut_(None)


def test_panel_toggle_survives_button_window_with_no_screen(capsys):
    """agentd.log: btn_window.screen() was None -> AttributeError in toggle."""
    import pytest
    from unittest.mock import MagicMock, patch

    pytest.importorskip("AppKit")
    from agentic_os.ui import panel as panel_mod

    class Rect:
        def __init__(self, x, y, w, h):
            self.origin = type("P", (), {"x": x, "y": y})()
            self.size = type("S", (), {"width": w, "height": h})()

    cp = panel_mod.CapturePanel.alloc().init()
    cp.panel = MagicMock()
    cp.panel.isVisible.return_value = False
    cp.panel.frame.return_value = Rect(0, 0, 1040, 640)
    cp.webview = MagicMock()
    win = MagicMock()
    win.frame.return_value = Rect(700, 949, 30, 33)
    win.screen.return_value = None
    cp.anchor_button = MagicMock()
    cp.anchor_button.window.return_value = win
    cp._maybe_resume_session = lambda: None
    cp.refreshBoard_ = lambda x: None
    main = MagicMock()
    main.visibleFrame.return_value = Rect(0, 0, 1512, 948)

    fake = MagicMock()
    fake.mainScreen.return_value = main
    fake.screens.return_value = [main]
    with patch.object(panel_mod, "NSScreen", fake), patch.object(panel_mod, "NSApplication"):
        cp.toggle()  # must not raise
    cp.panel.setFrameOrigin_.assert_called_once()
    cp.panel.makeKeyAndOrderFront_.assert_called_once()

    # no screen at all: do nothing, no exception
    cp.panel.reset_mock()
    fake = MagicMock()
    fake.mainScreen.return_value = None
    fake.screens.return_value = []
    with patch.object(panel_mod, "NSScreen", fake), patch.object(panel_mod, "NSApplication"):
        cp.toggle()
    cp.panel.makeKeyAndOrderFront_.assert_not_called()
    assert "no screen" in capsys.readouterr().out
