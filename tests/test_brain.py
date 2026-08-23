from datetime import date

import pytest

from agentic_os.brain import BrainStore
from agentic_os.task_model import Task


@pytest.fixture
def store(tmp_path):
    return BrainStore(tmp_path)


def test_ensure_files_creates_category_files(store, tmp_path):
    store.ensure_files()
    for cat in ("personal", "work", "freelance"):
        p = tmp_path / "tasks" / f"{cat}.md"
        assert p.exists()
        assert p.read_text().startswith(f"# {cat.capitalize()} tasks")


def test_add_and_list(store):
    store.add(Task(text="buy milk"), "personal")
    store.add(Task(text="invoice Acme", due=date(2026, 7, 10), clients=["acme"]), "freelance")
    rows = store.list()
    assert [(c, i, t.text) for c, i, t in rows] == [
        ("personal", 1, "buy milk"),
        ("freelance", 1, "invoice Acme"),
    ]


def test_list_single_category(store):
    store.add(Task(text="a"), "work")
    store.add(Task(text="b"), "personal")
    rows = store.list("work")
    assert len(rows) == 1
    assert rows[0][2].text == "a"


def test_complete_marks_done_and_survives_reload(store, tmp_path):
    store.add(Task(text="a"), "personal")
    store.add(Task(text="b"), "personal")
    done = store.complete("personal", 1)
    assert done.text == "a"
    content = (tmp_path / "tasks" / "personal.md").read_text()
    assert "- [x] a" in content
    assert "- [ ] b" in content


def test_indices_stable_after_completion(store):
    store.add(Task(text="a"), "personal")
    store.add(Task(text="b"), "personal")
    store.complete("personal", 1)
    rows = store.list("personal")  # done hidden by default
    assert [(i, t.text) for _, i, t in rows] == [(2, "b")]
    done_again = store.complete("personal", 2)
    assert done_again.text == "b"


def test_complete_missing_index_raises(store):
    store.ensure_files()
    with pytest.raises(IndexError):
        store.complete("personal", 5)


def test_unknown_category_raises(store):
    with pytest.raises(ValueError):
        store.add(Task(text="x"), "chores")


def test_add_preserves_manual_edits(store, tmp_path):
    store.ensure_files()
    p = tmp_path / "tasks" / "personal.md"
    p.write_text(p.read_text() + "- [ ] manually added by a Claude session\n")
    store.add(Task(text="from app"), "personal")
    content = p.read_text()
    assert "manually added by a Claude session" in content
    assert "from app" in content


def test_defer_rewrites_due_date_and_survives_reload(store, tmp_path):
    store.add(Task(text="a", due=date(2026, 7, 1)), "personal")
    rolled = store.defer("personal", 1, date(2026, 7, 10))
    assert rolled.text == "a"
    assert rolled.due == date(2026, 7, 10)
    content = (tmp_path / "tasks" / "personal.md").read_text()
    assert "!2026-07-10" in content
    assert "!2026-07-01" not in content


def test_defer_does_not_mark_done(store):
    store.add(Task(text="a"), "personal")
    rolled = store.defer("personal", 1, date(2026, 7, 10))
    assert rolled.done is False


def test_defer_missing_index_raises(store):
    store.ensure_files()
    with pytest.raises(IndexError):
        store.defer("personal", 3, date(2026, 7, 10))
