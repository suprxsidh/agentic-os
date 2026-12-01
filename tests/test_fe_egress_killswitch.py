from friction_engine import killswitch


def test_round_trip(tmp_path):
    flags = tmp_path / "flags"
    assert not killswitch.is_killed(flags)
    killswitch.kill(flags, "because")
    assert killswitch.is_killed(flags)
    assert "because" in (flags / "KILL").read_text()
    killswitch.clear(flags)
    assert not killswitch.is_killed(flags)
    killswitch.clear(flags)  # clearing twice is safe
