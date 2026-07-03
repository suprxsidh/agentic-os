from __future__ import annotations


def compute_panel_origin(
    btn_x: float, btn_y: float, btn_w: float, btn_h: float,
    screen_x: float, screen_y: float, screen_w: float, screen_h: float,
    panel_w: float, panel_h: float,
    margin: float = 8.0, gap: float = 4.0,
) -> tuple[float, float]:
    """Anchor a panel under a status-item button, clamped to stay on screen."""
    x = btn_x + btn_w / 2 - panel_w / 2
    x = max(screen_x + margin, min(x, screen_x + screen_w - panel_w - margin))
    y = btn_y - panel_h - gap
    return x, y
