from agentic_os.routing import route_input


def test_empty_and_whitespace_are_noop():
    assert route_input("", 0) == ("noop", "")
    assert route_input("   ", 0) == ("noop", "")


def test_plate_command():
    assert route_input("/plate", 0) == ("plate", "")


def test_confirm_only_with_single_pending():
    assert route_input("yes", 1) == ("confirm", "")
    assert route_input("OK", 1) == ("confirm", "")
    assert route_input("yes", 2) == ("confirm_ambiguous", "")
    # no pending: "yes" is just a message to Kai
    assert route_input("yes", 0) == ("chat", "yes")


def test_question_prefix_is_explicit_chat():
    assert route_input("?what did we do today", 0) == ("chat", "what did we do today")
    assert route_input("?  ", 0) == ("noop", "")
    # ?-prefix wins even when the text carries capture markers
    assert route_input("?did I finish the @acme invoice", 0) == (
        "chat", "did I finish the @acme invoice"
    )


def test_markered_text_captures():
    assert route_input("rotate creds !2026-07-31", 0) == (
        "capture", "rotate creds !2026-07-31"
    )
    assert route_input("send invoice @acme", 1) == ("capture", "send invoice @acme")
    assert route_input("outline #work !friday", 0) == ("capture", "outline #work !friday")


def test_plain_text_defaults_to_chat():
    assert route_input("buy milk", 0) == ("chat", "buy milk")
    assert route_input("hi who u", 0) == ("chat", "hi who u")
    assert route_input("move the smoke event to 4pm", 0) == (
        "chat", "move the smoke event to 4pm"
    )
