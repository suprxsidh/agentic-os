from friction_engine.killswitch import is_killed, kill
from agentic_os.ui import fe_toggle


def test_title_on(tmp_path):
    assert fe_toggle.title(tmp_path) == "Friction engine: on (click to stop)"


def test_title_stopped(tmp_path):
    kill(tmp_path, "x")
    assert fe_toggle.title(tmp_path) == "Friction engine: stopped (click to resume)"


def test_toggle_kills_then_clears(tmp_path):
    d = tmp_path / "flags"
    assert fe_toggle.toggle(d) == "stopped"
    assert is_killed(d)
    assert fe_toggle.toggle(d) == "on"
    assert not is_killed(d)


def test_toggle_reason_is_menu_bar(tmp_path):
    fe_toggle.toggle(tmp_path)
    assert (tmp_path / "KILL").read_text().splitlines()[1] == "menu-bar"
