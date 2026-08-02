from agentic_os.applescript import applescript_string


def test_wraps_plain_value_in_quotes():
    assert applescript_string("hello") == '"hello"'


def test_escapes_double_quotes():
    assert applescript_string('say "hi"') == '"say \\"hi\\""'


def test_escapes_backslashes():
    assert applescript_string("back\\slash") == '"back\\\\slash"'


def test_escapes_backslash_before_quote_in_correct_order():
    assert applescript_string('a\\"b') == '"a\\\\\\"b"'
