from datetime import date

from agentic_os.directives import append_directive, load_directives_text, read_directives


def test_read_directives_missing_file_returns_empty(tmp_path):
    assert read_directives(tmp_path) == []


def test_load_directives_text_placeholder_when_empty(tmp_path):
    assert load_directives_text(tmp_path) == "(none yet)"


def test_append_directive_creates_file_and_persists(tmp_path):
    result = append_directive(tmp_path, "always separate work from personal", when=date(2026, 8, 20))
    assert result == "always separate work from personal"
    directives = read_directives(tmp_path)
    assert len(directives) == 1
    assert "always separate work from personal" in directives[0]
    assert "2026-08-20" in directives[0]


def test_append_directive_appends_without_clobbering(tmp_path):
    append_directive(tmp_path, "first rule", when=date(2026, 8, 20))
    append_directive(tmp_path, "second rule", when=date(2026, 8, 21))
    directives = read_directives(tmp_path)
    assert len(directives) == 2
    assert "first rule" in directives[0]
    assert "second rule" in directives[1]


def test_load_directives_text_renders_bullets(tmp_path):
    append_directive(tmp_path, "never schedule work on Sundays", when=date(2026, 8, 20))
    text = load_directives_text(tmp_path)
    assert text.startswith("- never schedule work on Sundays")
