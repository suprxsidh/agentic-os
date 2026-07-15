from agentic_os.ui.aurora_render import render_shell, render_state

# `minimal_model` is a pytest fixture in tests/conftest.py so it survives
# Task 6's deletion of test_board_render.py.


def test_shell_is_static_and_complete():
    shell = render_shell()
    for needle in (
        'id="gl"', 'id="say"', 'id="line"', 'id="schedule"', 'id="tasks"',
        'id="pending"', "function applyState", "function showThinking",
        "function pauseShader", "function resumeShader", "function focusSay",
        '"ready"', '"say"',
    ):
        assert needle in shell, needle
    # the canned voice demo must not ship
    assert "VOICE" not in shell
    assert "FALLBACK" not in shell
    # no data baked into the shell
    assert "Masters 27" not in shell


def test_state_shape_and_line_passthrough(minimal_model):
    state = render_state(minimal_model, "<div>hi</div>", [])
    assert set(state) == {"schedule_html", "tasks_html", "line_html", "pending_html"}
    assert state["line_html"] == "<div>hi</div>"
    assert render_state(minimal_model, None, [])["line_html"] is None


def test_state_escapes_task_text(minimal_model):
    state = render_state(minimal_model, None, [])
    assert "<script>" not in state["tasks_html"]


def test_pending_renders_confirm_button(minimal_model):
    state = render_state(minimal_model, None, [(7, "move standup to 4pm")])
    assert 'data-id="7"' in state["pending_html"]
    assert "confirmPending" in state["pending_html"]
    assert "move standup to 4pm" in state["pending_html"]


def test_columns_scroll_when_content_overflows():
    # live smoke 2026-07-15: long task lists were clipped at the viewport
    shell = render_shell()
    col_rule = shell.split(".col {", 1)[1].split("}", 1)[0]
    assert "max-height: 100%" in col_rule, col_rule
    assert "overflow-y: auto" in col_rule, col_rule
    assert "overflow: hidden" not in col_rule, col_rule


def test_state_renders_upcoming_with_due_chip(minimal_model):
    state = render_state(minimal_model, None, [])
    html = state["tasks_html"]
    assert "<h2>Upcoming</h2>" in html
    assert "ship panel" in html
    assert '<span class="due">' in html


def test_projects_render_collapsed_with_count_and_toggle(minimal_model):
    state = render_state(minimal_model, None, [])
    html = state["tasks_html"]
    assert '"proj collapsed"' in html
    assert "toggleProj(this)" in html
    assert '<span class="cnt">1</span>' in html
    shell = render_shell()
    assert "function toggleProj" in shell
    assert ".proj.collapsed" in shell


def test_shell_has_no_stray_control_chars():
    # regression: CSS "\25B8" was eaten by Python's octal escape -> U+0015 + "B8"
    shell = render_shell()
    assert "\x15" not in shell
    assert "▸" in shell  # the collapse arrow, as a real character
