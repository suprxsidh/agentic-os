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
