from datetime import date, datetime

from agentic_os.board import BoardModel, TimelineEntry
from agentic_os.task_model import Task
from agentic_os.ui.board_render import render_board

TODAY = date(2026, 7, 6)


def _dt(h, m=0):
    return datetime(2026, 7, 6, h, m)


def _empty_model():
    return BoardModel(
        timeline=[],
        span_start=_dt(8),
        span_end=_dt(20),
        calendar_error=False,
        overdue=[],
        due_today=[],
        project_actions=[],
    )


def _model(**overrides):
    base = dict(
        timeline=[
            TimelineEntry("free", _dt(8), _dt(9), "", ""),
            TimelineEntry("event", _dt(9), _dt(10), "standup", "Work"),
            TimelineEntry("free", _dt(10), _dt(20), "", ""),
        ],
        span_start=_dt(8),
        span_end=_dt(20),
        calendar_error=False,
        overdue=[("work", 1, Task(text="fix deploy", due=date(2026, 7, 1)))],
        due_today=[("personal", 2, Task(text="call dentist", due=TODAY))],
        project_actions=[("agentic-os", ["board UI"])],
    )
    base.update(overrides)
    return BoardModel(**base)


def test_document_contains_events_tasks_and_projects():
    html = render_board(_model(), TODAY)
    assert html.lstrip().lower().startswith("<!doctype html")
    assert "standup" in html
    assert "09:00" in html
    assert "fix deploy" in html
    assert "call dentist" in html
    assert "agentic-os" in html
    assert "board UI" in html


def test_checkboxes_carry_category_and_index():
    html = render_board(_model(), TODAY)
    assert 'data-category="work"' in html
    assert 'data-index="1"' in html
    assert 'data-category="personal"' in html
    assert 'data-index="2"' in html
    assert "messageHandlers.board.postMessage" in html


def test_user_text_is_escaped():
    evil = Task(text='<script>alert("x")</script>', due=TODAY)
    html = render_board(_model(due_today=[("personal", 1, evil)]), TODAY)
    assert "<script>alert(" not in html
    assert "&lt;script&gt;" in html


def test_event_titles_are_escaped():
    tl = [TimelineEntry("event", _dt(9), _dt(10), "<img src=x onerror=y>", "Cal")]
    html = render_board(_model(timeline=tl), TODAY)
    assert "<img src=x" not in html


def test_no_external_urls():
    html = render_board(_model(), TODAY)
    assert "http://" not in html
    assert "https://" not in html


def test_overlay_present_only_when_given():
    without = render_board(_model(), TODAY)
    assert 'id="overlay"' not in without
    with_overlay = render_board(_model(), TODAY, overlay="added to personal")
    assert 'id="overlay"' in with_overlay
    assert "added to personal" in with_overlay


def test_overlay_text_is_escaped():
    html = render_board(_model(), TODAY, overlay="<b>bold</b>")
    assert "<b>bold</b>" not in html


def test_calendar_error_note():
    html = render_board(_model(calendar_error=True, timeline=[]), TODAY)
    assert "calendar unavailable" in html


def test_free_blocks_render_with_duration_proportional_flex():
    html = render_board(_model(), TODAY)
    # 8-9 free block = 60 minutes, 10-20 free block = 600 minutes
    assert "flex-grow: 60" in html
    assert "flex-grow: 600" in html


def test_pending_rows_render_with_confirm_buttons():
    html = render_board(_model(), TODAY, overlay="reply text",
                        pending=[(1, "Move 'standup' to 2026-07-07 14:00")])
    assert "Move" in html and "standup" in html and "2026-07-07 14:00" in html
    assert 'data-id="1"' in html
    assert "confirmPending(this)" in html
    assert '"confirm_pending"' in html  # the JS posts this action name


def test_pending_descriptions_are_escaped():
    html = render_board(_model(), TODAY, overlay=None,
                        pending=[(1, "<script>alert(1)</script>")])
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_pending_without_overlay_text_still_shows_strip():
    html = render_board(_model(), TODAY, overlay=None, pending=[(2, "Cancel 'Dentist'")])
    assert 'id="overlay"' in html
    assert 'data-id="2"' in html


def test_no_overlay_and_no_pending_renders_no_strip():
    html = render_board(_model(), TODAY, overlay=None, pending=None)
    assert 'id="overlay"' not in html


def test_kai_strip_rendered_and_escaped():
    html = render_board(_empty_model(), date(2026, 7, 12), kai_brief="- open <vyoma> tonight")
    assert 'id="kai"' in html
    assert "&lt;vyoma&gt;" in html


def test_no_strip_without_brief():
    html = render_board(_empty_model(), date(2026, 7, 12))
    assert 'id="kai"' not in html


def test_kai_brief_inline_markdown_rendered():
    html = render_board(
        _empty_model(), date(2026, 7, 12),
        kai_brief="- **key dies** in *19* days",
    )
    assert "<strong>key dies</strong>" in html
    assert "<em>19</em>" in html
    assert "**" not in html


def test_kai_brief_markdown_does_not_bypass_escaping():
    html = render_board(
        _empty_model(), date(2026, 7, 12),
        kai_brief="**<b>bold</b>**",
    )
    assert "<strong>&lt;b&gt;bold&lt;/b&gt;</strong>" in html
    assert "<b>" not in html


def test_kai_brief_leading_dash_becomes_bullet():
    html = render_board(
        _empty_model(), date(2026, 7, 12),
        kai_brief="- first thing\n- second - with dash",
    )
    assert "<div>• first thing</div>" in html
    assert "<div>• second - with dash</div>" in html


def test_kai_strip_spans_full_width_not_flex_column():
    html = render_board(_empty_model(), date(2026, 7, 12), kai_brief="- x")
    assert "grid-column: 1 / -1" in html
    assert "clear: both" not in html


def test_overlay_renders_markdown_not_raw():
    html = render_board(_model(), TODAY, overlay="**done** and *noted*")
    assert "<strong>done</strong>" in html
    assert "<em>noted</em>" in html
    assert "**" not in html
