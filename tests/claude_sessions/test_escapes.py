"""L5: pane text is fetched with escapes. Logic runs on plain text; the phone gets only SGR colour codes."""
import re

from agentic_os import claude_sessions as cs
from .conftest import CLAUDE_PROMPT

ESC = "\x1b"
SECRET = "sk-" + "a1B2c3D4e5F6g7H8i9J0"
RED = f"{ESC}[38:2::205:49:49m"
RESET = f"{ESC}[39m"
NOISE = (f"{ESC}]8;;https://example.com{ESC}\\link{ESC}]8;;{ESC}\\"      # OSC 8 hyperlink, ST end
         f"{ESC}]0;title\x07{ESC}(B{ESC}[K{ESC}[?25l")                  # OSC 0, BEL end, charset, erase, cursor


def _only_sgr(s: str) -> bool:
    """Every escape in s is a plain SGR sequence: ESC [ digits and semicolons m."""
    return ESC not in re.sub(r"\x1b\[[0-9;]*m", "", s) and "\x07" not in s and "\r" not in s


def test_strip_escapes_removes_osc_csi_charset_and_controls():
    raw = f"{RED}hello{RESET}{NOISE}\r\nnext\x07line"
    assert cs.strip_escapes(raw) == "hellolink\nnextline"


def test_unterminated_osc_stops_at_line_end():
    assert cs.strip_escapes(f"a{ESC}]0;never ends\nb") == "a\nb"


def test_phone_line_keeps_only_sgr_and_normalises_truecolour():
    out = cs.phone_line(f"{RED}red{RESET} {NOISE}x{ESC}[0;1m")
    assert _only_sgr(out)
    assert f"{ESC}[38;2;205;49;49m" in out and "38:2" not in out
    assert cs.strip_escapes(out) == "red linkx"


def test_phone_line_cuts_visible_text_not_escapes():
    out = cs.phone_line(f"{RED}{'x' * 500}{RESET}", limit=400)
    assert len(cs.strip_escapes(out)) == 400 and _only_sgr(out)


def test_phone_line_plain_when_colours_off(monkeypatch):
    monkeypatch.setattr(cs, "PHONE_COLOURS", False)
    out = cs.phone_line(f"{RED}red{RESET}{NOISE}")
    assert ESC not in out and out == "redlink"


def test_wezterm_is_asked_for_escapes(fake):
    cs.tail(1, 5)
    assert any(c[0] == "get-text" and "--escapes" in c for c in fake.calls)


def test_coloured_secret_is_masked_hashed_plain_and_reaches_phone_as_sgr_only(fake):
    # A colour code sits inside the secret: only text with the codes removed shows it as a secret.
    split = f"key {RED}{SECRET[:8]}{RESET}{ESC}[1m{SECRET[8:]}{ESC}[0m {NOISE}"
    coloured = f"{split}\n" + CLAUDE_PROMPT
    plain = f"key {SECRET} link\n" + CLAUDE_PROMPT
    fake.panes[1] = dict(fake.panes[1], screen=coloured)

    # 1. plain text for all logic: the secret is whole, so masking and the log cut see it
    assert cs.strip_escapes(coloured) == plain
    assert cs._cut(cs.tail(1, 20))[0] == "[redacted]"
    assert SECRET not in "".join(cs._cut(cs.tail(1, 20)))
    # 2. the hash ignores colour: same value as for the plain screen, and for another colouring
    assert cs.screen_hash(cs._get_text(1, 60)) == cs.screen_hash(plain)
    fake.panes[1] = dict(fake.panes[1], screen=coloured.replace("205:49:49", "1:2:3"))
    assert cs.screen_hash(cs._get_text(1, 60)) == cs.screen_hash(plain)
    # 3. the phone reply carries colours, only as SGR, plus the hash of the plain screen
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "n": 20})
    assert r["ok"] and r["screen_hash"] == cs.screen_hash(plain)
    assert all(_only_sgr(ln) for ln in r["lines"])
    # R7: a line holding a secret never reaches the phone, not even coloured.
    assert r["lines"][0] == "[redacted]"
    assert SECRET not in "".join(r["lines"])


def test_tail_phone_lines_redacts_secret_lines_only(fake):
    screen = f"before\napi_key = {SECRET}\n{RED}after{RESET}\n" + CLAUDE_PROMPT
    fake.panes[1] = dict(fake.panes[1], screen=screen)
    lines = cs.tail_phone_lines(1, 20)
    assert "[redacted]" in lines
    assert SECRET not in "".join(lines)
    assert any(cs.strip_escapes(ln) == "after" for ln in lines)
    # clean lines keep their colour
    assert any(f"{ESC}[38;2;205;49;49m" in ln for ln in lines)
