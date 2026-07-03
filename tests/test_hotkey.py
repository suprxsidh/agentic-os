import pytest

from agentic_os.ui.hotkey import parse_hotkey_spec


def test_option_space_symbol_form():
    keycode, modifiers = parse_hotkey_spec("⌥Space")
    assert keycode == 0x31       # kVK_Space
    assert modifiers == 0x0800   # optionKey


def test_word_form_with_plus():
    keycode, modifiers = parse_hotkey_spec("opt+space")
    assert keycode == 0x31
    assert modifiers == 0x0800


def test_multiple_modifiers():
    keycode, modifiers = parse_hotkey_spec("cmd+shift+space")
    assert keycode == 0x31
    assert modifiers == 0x0100 | 0x0200


def test_unknown_key_raises():
    with pytest.raises(ValueError, match="unknown key"):
        parse_hotkey_spec("opt+q")


def test_unknown_modifier_raises():
    with pytest.raises(ValueError, match="unknown modifier"):
        parse_hotkey_spec("hyper+space")


def test_empty_spec_raises():
    with pytest.raises(ValueError, match="empty hotkey spec"):
        parse_hotkey_spec("   ")
