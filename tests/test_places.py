from agentic_os import places


def _write(tmp_path, name, text):
    (tmp_path / "kai").mkdir(exist_ok=True)
    (tmp_path / "kai" / name).write_text(text)


def test_office_mac_is_office(tmp_path):
    _write(tmp_path, "office-macs.txt", "78:18:ec:6d:15:80  # office\n")
    assert places.current_place({"en6": "78:18:EC:6D:15:80"}, tmp_path) == "office"


def test_home_mac_is_home(tmp_path):
    _write(tmp_path, "home-macs.txt", "aa:bb:cc:dd:ee:ff\n")
    assert places.current_place({"en0": "aa:bb:cc:dd:ee:ff"}, tmp_path) == "home"


def test_unknown_is_other(tmp_path):
    _write(tmp_path, "office-macs.txt", "78:18:ec:6d:15:80\n")
    assert places.current_place({"en0": "11:22:33:44:55:66"}, tmp_path) == "other"


def test_empty_home_file_is_other(tmp_path):
    _write(tmp_path, "home-macs.txt", "")
    assert places.current_place({"en0": "11:22:33:44:55:66"}, tmp_path) == "other"
    assert places.current_place({}, tmp_path) == "other"


def test_office_wins_if_both(tmp_path):
    _write(tmp_path, "office-macs.txt", "aa:bb:cc:dd:ee:ff\n")
    _write(tmp_path, "home-macs.txt", "aa:bb:cc:dd:ee:ff\n")
    assert places.current_place({"en0": "aa:bb:cc:dd:ee:ff"}, tmp_path) == "office"


def test_learn_place_home(tmp_path):
    assert places.learn_place(tmp_path, "home", {"en0": "AA:BB:CC:DD:EE:FF"}) == {"aa:bb:cc:dd:ee:ff"}
    assert places.load_place_macs(tmp_path, "home") == {"aa:bb:cc:dd:ee:ff"}


def test_cli_learn_home_needs_confirm(tmp_path, monkeypatch, capsys):
    from agentic_os import cli, office

    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    monkeypatch.setattr(office, "current_fingerprints", lambda: {"en0": "aa:bb:cc:dd:ee:ff"})
    cli.main(["routines", "learn-home"])
    assert "learn-home --confirm" in capsys.readouterr().out
    assert places.load_place_macs(tmp_path, "home") == set()
    cli.main(["routines", "learn-home", "--confirm"])
    assert places.load_place_macs(tmp_path, "home") == {"aa:bb:cc:dd:ee:ff"}
    assert places.load_place_macs(tmp_path, "office") == set()
