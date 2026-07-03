from datetime import date

from agentic_os.task_model import CATEGORIES, Task, parse_line, to_line


def test_categories_closed_set():
    assert CATEGORIES == ("personal", "work", "freelance")


def test_parse_full_line():
    t = parse_line("- [ ] invoice Acme !2026-07-10 @acme #billing")
    assert t == Task(
        text="invoice Acme",
        done=False,
        due=date(2026, 7, 10),
        clients=["acme"],
        tags=["billing"],
    )


def test_parse_done_line():
    t = parse_line("- [x] ship report")
    assert t.done is True
    assert t.text == "ship report"
    assert t.due is None


def test_parse_non_task_lines():
    assert parse_line("# Personal tasks") is None
    assert parse_line("") is None
    assert parse_line("some prose") is None


def test_round_trip():
    line = "- [ ] invoice Acme !2026-07-10 @acme #billing"
    assert to_line(parse_line(line)) == line


def test_to_line_minimal():
    assert to_line(Task(text="buy milk")) == "- [ ] buy milk"
