from datetime import date

from agentic_os import managers, meeting

T = date(2026, 11, 12)


def mk(brain, name, band="active", ask="", contact=date(2026, 9, 11)):
    (brain / "projects").mkdir(parents=True, exist_ok=True)
    (brain / "projects" / f"{name}.md").write_text(f"# {name}\n**Status:** active\n")
    m = managers.Manager(name, band=band, last_contact=contact, ask=ask, ask_since=T if ask else None)
    managers.save_manager(brain, m)
    return m


def test_stale_chip_uses_date_and_fixed_words(tmp_path):
    m = mk(tmp_path, "gesturejam", "stale",
           "Please contact the owner to ask for an update on gesturejam.")
    t = meeting.chip_text(tmp_path, m)
    assert t == "gesturejam: stale since Sep 11. Revive, park, done?"
    m2 = mk(tmp_path, "deck", "active", "Deck has had no contact since Aug 27. Ask the owner for a status update.")
    assert meeting.chip_text(tmp_path, m2) == "deck: stale since Aug 27. Revive, park, done?"


def test_waiting_chip_short_and_no_owner(tmp_path):
    m = mk(tmp_path, "gravbox", "active", "Is the new physics ok? I need your call before I go on and write more tests for it all.")
    t = meeting.chip_text(tmp_path, m)
    assert t.startswith("gravbox: waiting on you: Is the new physics ok?") and len(t) < 90
    m = mk(tmp_path, "zed", "active", "Ask the owner about it")
    t = meeting.chip_text(tmp_path, m)
    assert "owner" not in t.lower() and t == "zed: waiting on you: needs your answer"


def test_excluded_chips(tmp_path):
    assert meeting.chip_text(tmp_path, mk(tmp_path, "opencode-portfolio", "stale", "x is stale. Still parked?")) == ""
    assert meeting.chip_text(tmp_path, mk(tmp_path, "opencode-projects", "stale", "x is stale")) == ""
    assert meeting.chip_text(tmp_path, mk(tmp_path, "vyoma", "active", "waiting")) == ""  # freelance
    assert meeting.chip_text(tmp_path, mk(tmp_path, "oldie", "hard_completed", "x")) == ""
    assert meeting.chip_text(tmp_path, mk(tmp_path, "eagle-eye-networks", "active", "x")) == ""
    assert meeting.chip_text(tmp_path, mk(tmp_path, "quiet", "active", "")) == ""
