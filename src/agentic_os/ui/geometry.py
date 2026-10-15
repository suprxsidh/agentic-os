from __future__ import annotations


def compute_panel_origin(
    btn_x: float, btn_y: float, btn_w: float, btn_h: float,
    screen_x: float, screen_y: float, screen_w: float, screen_h: float,
    panel_w: float, panel_h: float,
    margin: float = 8.0, gap: float = 4.0,
) -> tuple[float, float]:
    """Anchor a panel's right edge to the button's right edge (hugging left), clamped to stay on screen."""
    x = btn_x + btn_w - panel_w
    x = max(screen_x + margin, min(x, screen_x + screen_w - panel_w - margin))
    y = btn_y - panel_h - gap
    return x, y


def pick_screen(*candidates):
    """First candidate that is not None (window screen, main screen, first screen)."""
    for c in candidates:
        if c is not None:
            return c
    return None
