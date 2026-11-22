from agentic_os import hands


def test_split_data_moves_data_to_user():
    system = hands.build_system({"now": "x", "a": 1})
    head, user = hands.split_data(system, "open arc")
    assert "Data:" not in head.splitlines()[-1] and head == system.rpartition("\nData: ")[0]
    assert user.startswith('Data: {"now": "x", "a": 1}') and user.endswith("open arc")


def test_system_head_is_fixed_when_data_changes():
    a, _ = hands.split_data(hands.build_system({"now": "1"}), "u")
    b, _ = hands.split_data(hands.build_system({"now": "2"}), "u")
    assert a == b


def test_no_data_marker_leaves_text_alone():
    assert hands.split_data("plain", "u") == ("plain", "u")
