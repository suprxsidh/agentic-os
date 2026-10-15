from agentic_os.ui.geometry import compute_panel_origin


def test_hugs_left_of_button_when_room_on_both_sides():
    # button at x=700, w=30 (right edge 730), 1512-wide screen, 480-wide panel
    x, y = compute_panel_origin(
        btn_x=700, btn_y=949, btn_w=30, btn_h=33,
        screen_x=0, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == 700 + 30 - 480  # panel's right edge at button's right edge
    assert y == 949 - 348 - 4  # just below the button, gap=4


def test_clamps_to_left_edge():
    x, _ = compute_panel_origin(
        btn_x=0, btn_y=949, btn_w=30, btn_h=33,
        screen_x=0, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == 8  # margin, not a negative/off-screen coordinate


def test_clamps_to_right_edge():
    x, _ = compute_panel_origin(
        btn_x=1490, btn_y=949, btn_w=30, btn_h=33,
        screen_x=0, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == 1512 - 480 - 8


def test_respects_nonzero_screen_origin():
    # secondary monitor to the left, screen_x negative; button mid-monitor
    # so the result stays unclamped and just reflects the offset origin
    x, y = compute_panel_origin(
        btn_x=-800, btn_y=100, btn_w=30, btn_h=33,
        screen_x=-1512, screen_y=0, screen_w=1512, screen_h=948,
        panel_w=480, panel_h=348,
    )
    assert x == -800 + 30 - 480  # -1250, unclamped
    assert y == 100 - 348 - 4


def test_pick_screen_falls_back_past_none():
    from agentic_os.ui.geometry import pick_screen

    assert pick_screen(None, "main", "first") == "main"
    assert pick_screen(None, None, "first") == "first"
    assert pick_screen("own", "main") == "own"
    assert pick_screen(None, None, None) is None
