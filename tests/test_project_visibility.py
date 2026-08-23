import json

from agentic_os.project_visibility import load_hidden, toggle_hidden


def test_load_hidden_defaults_empty_when_no_file(tmp_path):
    assert load_hidden(tmp_path) == set()


def test_toggle_hidden_hides_then_unhides(tmp_path):
    assert toggle_hidden(tmp_path, "boardom") is True
    assert load_hidden(tmp_path) == {"boardom"}
    assert toggle_hidden(tmp_path, "boardom") is False
    assert load_hidden(tmp_path) == set()


def test_toggle_hidden_persists_across_loads(tmp_path):
    toggle_hidden(tmp_path, "vyoma")
    toggle_hidden(tmp_path, "dynotifs")
    assert load_hidden(tmp_path) == {"vyoma", "dynotifs"}


def test_toggle_hidden_only_affects_named_stem(tmp_path):
    toggle_hidden(tmp_path, "vyoma")
    toggle_hidden(tmp_path, "dynotifs")
    toggle_hidden(tmp_path, "vyoma")  # unhide vyoma only
    assert load_hidden(tmp_path) == {"dynotifs"}


def test_load_hidden_survives_malformed_json(tmp_path):
    (tmp_path / "project_visibility.json").write_text("not json{{{")
    assert load_hidden(tmp_path) == set()


def test_load_hidden_survives_non_dict_json(tmp_path):
    # a JSON file that parses fine but isn't the expected shape (bare
    # string/number/list/null) must degrade gracefully, not raise —
    # same lesson as CLAUDE.md's JSON state-file TypeError note.
    for payload in ('"just a string"', "42", "null", "[1, 2, 3]"):
        (tmp_path / "project_visibility.json").write_text(payload)
        assert load_hidden(tmp_path) == set()


def test_load_hidden_survives_hidden_key_wrong_type(tmp_path):
    (tmp_path / "project_visibility.json").write_text(json.dumps({"hidden": "boardom"}))
    assert load_hidden(tmp_path) == set()
